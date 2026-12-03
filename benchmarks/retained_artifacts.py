"""Retire MiCall scratch after retaining final data and computed measurements.

MiCall's --keep_scratch is necessary to expose some final files, but its
large intermediate SAM/FASTQ/remapping files are not benchmark evidence.
Move terminal data out of scratch *after* the container and score extraction.
Never delete the arm's results, timing, logs, or independent JSONL report.

The terminal policy is fail-closed. Deletion requires sealed terminal evidence
(metrics on success, a failure receipt otherwise), verified source hashes and
an observed-dead container. Until then scratch and logs are preserved. Final
scientific tables may be plain or losslessly compressed: retention recognises
both and verifies the SHA-256 of the *uncompressed* logical content, which is
the interface the compression workfront registers its reader through.
"""
import argparse
import bz2
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import time

# Intermediate read-level tables are large, regenerable and NOT final metrics.
INTERMEDIATE_CSV = {
    "aligned.csv", "unstitched_aligned.csv",
    "remap.csv", "unstitched_remap.csv",
}
try:
    from benchmarks.retention_policy import allowed, POLICY, NATIVE_FILES, SCIENTIFIC
except ImportError:
    from retention_policy import allowed, POLICY, NATIVE_FILES, SCIENTIFIC
# Visual outputs are never scientific evidence, at any nesting depth. PDFs are
# included alongside raster/vector plots and page-layout figures.
VISUAL_EXTENSIONS = frozenset({".png", ".svg", ".jpg", ".jpeg", ".gif",
                               ".webp", ".bmp", ".tif", ".tiff", ".avif",
                               ".eps", ".pdf"})
ARM_NAMES = {"iva", "ivanka", "haploflow", "megahit",
             "abyss", "spades", "velvet"}
# Disposable read-level/al/index inputs. The check is applied to the logical
# name (one codec suffix stripped) so a compressed FASTQ is still disposable.
DISPOSABLE_SUFFIXES = frozenset({".fastq", ".fq", ".sam", ".bam", ".bai",
                                 ".bt2", ".bt2i", ".bt2b", ".ebwt",
                                 ".index", ".fai", ".dict", ".part", ".tmp"})
# Losslessly compressed final tables keep their logical scientific name. The
# compression workfront may register further codec suffixes; it never edits
# this module and this module never parses its files.
COMPRESSED_SUFFIXES = {".zst", ".gz", ".bz2", ".xz"}
CONTENT_HASHER = None  # optional callable(path) -> sha256 of logical content
RECEIPT_SCHEMA = "ivanka.retention.terminal.v1"


class RetentionGateError(RuntimeError):
    """Terminal preconditions are unmet; scratch and logs are preserved."""


def register_compressed_suffix(suffix):
    """Allow a lossless codec's final tables through the retention filter."""
    suffix = suffix.lower()
    if not suffix.startswith(".") or len(suffix) < 2:
        raise ValueError("compressed suffix must look like '.zst'")
    COMPRESSED_SUFFIXES.add(suffix)


def set_content_hasher(hasher):
    """Register logical-content hashing for compressed final tables.

    The compression workfront owns its reader. Retention only needs its digest
    of the uncompressed bytes so recorded SHA-256 values stay comparable.
    The reader is consulted only for files whose suffix is in
    COMPRESSED_SUFFIXES; plain finals are hashed directly. A codec-specific
    reader therefore cannot break arms that write uncompressed CSV/FASTA.
    """
    global CONTENT_HASHER
    if hasher is not None and not callable(hasher):
        raise ValueError("content hasher must be callable or None")
    CONTENT_HASHER = hasher


def logical_name(name):
    """Strip one recognised lossless codec suffix from a file name."""
    path = Path(name)
    if path.suffix.lower() in COMPRESSED_SUFFIXES:
        return path.stem
    return path.name


def _hash(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


class _BackportsZstdStream:
    """Minimal readable stream for backports.zstd without stream_reader."""

    def __init__(self, path, decompressor_cls):
        self._source = Path(path).open("rb")
        self._decoder = decompressor_cls()
        self._buffer = bytearray()
        self._eof = False

    def read(self, size=-1):
        if size == 0:
            return b""
        while not self._eof and (size < 0 or len(self._buffer) < size):
            block = self._source.read(65536) if self._decoder.needs_input else b""
            if not block and self._decoder.needs_input:
                raise RetentionGateError("incomplete zstd frame: " + self._source.name)
            limit = 1048576 if size < 0 else size - len(self._buffer)
            output = self._decoder.decompress(block, limit)
            if output:
                self._buffer.extend(output)
            if self._decoder.eof:
                if self._decoder.unused_data or self._source.read(1):
                    raise RetentionGateError("bytes follow zstd frame: " + self._source.name)
                self._eof = True
        if size < 0:
            data = bytes(self._buffer)
            self._buffer.clear()
            return data
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        return data

    def close(self):
        self._source.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def readable(self):
        return True


def _logical_stream(path):
    """Open a final table as a stream of its uncompressed bytes."""
    suffix = Path(path.name).suffix.lower()
    if suffix == ".gz":
        return gzip.open(path, "rb")
    if suffix == ".bz2":
        return bz2.open(path, "rb")
    if suffix == ".xz":
        return lzma.open(path, "rb")
    if suffix == ".zst":
        try:
            from backports.zstd import ZstdDecompressor
        except ImportError as exc:
            raise RetentionGateError(
                "zstd final table needs a registered content hasher") from exc
        return _BackportsZstdStream(path, ZstdDecompressor)
    return path.open("rb")


def content_sha256(path):
    """SHA-256 of the logical (uncompressed) content of a retained table.

    A registered reader is only used for recognised compressed suffixes. Plain
    finals must never be handed to a codec-only reader: doing so would fail
    every promotion and roll all scratch back, even when no codec is involved.
    """
    if (Path(path.name).suffix.lower() in COMPRESSED_SUFFIXES
            and CONTENT_HASHER is not None):
        return CONTENT_HASHER(path)
    hasher = hashlib.sha256()
    with _logical_stream(path) as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _retained(name):
    # Only scientific products may be promoted from container scratch;
    # controller receipts/logs must originate in the arm root.
    return (allowed(name) and
            (logical_name(name) in SCIENTIFIC
             or name.endswith(".zst.meta.json") and name[:-14] in SCIENTIFIC))


def _safe_existing(dst, src):
    if dst.is_symlink() or (dst.exists() and dst.is_dir()):
        raise ValueError(f"refusing to replace nonregular retained artifact: {dst}")
    if dst.exists() and _hash(dst) != _hash(src):
        raise ValueError(f"conflicting final artifact: {dst}")


def _assert_inside(path, base):
    """Refuse any target that resolves outside the arm's own directory tree."""
    resolved = Path(path).resolve()
    root = Path(base).resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError(f"retention target escaped arm directory: {path}")
    if Path(path).is_symlink():
        raise ValueError(f"retention target is a symlink: {path}")
    return resolved


def native_artifacts(arm, *, include_scratch=True):
    """Bind known native assembly outputs to their eventual retained paths.

    Identical root/scratch copies are one logical artifact. Different copies,
    unsafe paths or a changed file are evidence conflicts, not opportunities
    to choose the more favorable assembly.
    """
    arm = Path(arm)
    if arm.is_symlink() or not arm.is_dir():
        raise RetentionGateError("unsafe native evidence root")
    result = {}
    origins = [arm, arm / "scratch"] if include_scratch else [arm]
    for origin in origins:
        if origin.is_symlink() or (origin.exists() and not origin.is_dir()):
            raise RetentionGateError("unsafe native evidence directory")
        if not origin.exists():
            continue
        for directory in sorted(origin.glob("assembly_*")):
            if not re.fullmatch(r"assembly_[A-Za-z0-9_.-]+", directory.name) or directory.is_symlink() or not directory.is_dir():
                raise RetentionGateError("unsafe native assembly directory")
            for name in sorted(NATIVE_FILES):
                path = directory / name
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise RetentionGateError("unsafe native assembly file")
                if not path.exists():
                    continue
                _assert_inside(path, arm)
                key = directory.name + "/" + name
                digest = _hash(path)
                if key in result and result[key] != digest:
                    raise RetentionGateError("conflicting native assembly copies")
                result[key] = digest
    return result


def verify_native_artifacts(arm, evidence, *, include_scratch=False):
    """A legacy receipt without a native manifest makes no native claim."""
    if "native_outputs" not in evidence:
        return None
    expected = evidence["native_outputs"]
    if not isinstance(expected, dict) or expected != native_artifacts(
            arm, include_scratch=include_scratch):
        raise RetentionGateError("sealed native assembly evidence differs")
    return len(expected)


def _promotion_plan(arm):
    arm = Path(arm)
    scratch = arm / "scratch"
    if not scratch.exists() and not scratch.is_symlink():
        return None
    if arm.is_symlink() or scratch.is_symlink() or not scratch.is_dir():
        raise ValueError(f"unsafe benchmark scratch: {scratch}")
    chosen = []
    for item in sorted(scratch.iterdir()):
        if item.is_symlink():
            continue  # unlink during discard; never follow it
        if item.is_file() and _retained(item.name):
            target = arm / item.name
            if target.exists() and not target.is_symlink() and target.is_file():
                if _hash(target) != _hash(item):
                    # Historical MiCall versions may write different root and
                    # scratch results. Preserve both rather than overwriting.
                    target = arm / ("scratch_" + item.name)
            _safe_existing(target, item)
            chosen.append((item, target))
        elif item.is_dir() and re.fullmatch(r"assembly_[A-Za-z0-9_.-]+", item.name):
            directory = arm / item.name
            if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
                raise ValueError(f"unsafe retained native assembly directory: {directory}")
            for name in sorted(NATIVE_FILES):
                source = item / name
                if source.is_symlink():
                    raise ValueError(f"unsafe native assembly evidence: {source}")
                if not source.is_file():
                    continue
                target = directory / name
                _assert_inside(target, arm)
                _safe_existing(target, source)
                chosen.append((source, target))
    return chosen


def promote_finals(arm):
    """Move verified final scientific files out of scratch without discarding it."""
    plan = _promotion_plan(arm)
    if plan is None:
        return []
    promoted = []
    try:
        for source, target in plan:
            if target.exists():
                continue
            target.parent.mkdir(exist_ok=True)
            os.replace(source, target)
            promoted.append((source, target))
    except Exception:
        _rollback_promotion(promoted)
        raise
    return promoted


def _rollback_promotion(promoted):
    for source, target in reversed(promoted):
        if target.exists() and not source.exists() and not target.is_symlink():
            os.replace(target, source)


def _discard_scratch(arm):
    arm = Path(arm)
    scratch = arm / "scratch"
    if scratch.is_symlink() or (scratch.exists() and not scratch.is_dir()):
        raise ValueError(f"unsafe benchmark scratch: {scratch}")
    if not scratch.exists():
        return False
    shutil.rmtree(scratch)
    return True


def verify_policy_evidence(evidence, evidence_path, root):
    """No unknown receipt dependency may be silently discarded."""
    if not allowed(evidence_path.relative_to(root).as_posix()):
        raise RetentionGateError("terminal receipt not allowlisted")
    for name, record in evidence.get("metrics", {}).get("outputs", {}).items():
        if record.get("sha256") is not None and not allowed(name):
            raise RetentionGateError("unlisted scored output: " + name)
    for name in evidence.get("native_outputs", {}):
        if not allowed(name):
            raise RetentionGateError("unlisted native evidence: " + name)
    for name in evidence["source_hashes"]:
        path = root / name
        if path.is_relative_to(root) and path.is_file() and not allowed(name):
            raise RetentionGateError("unlisted local source evidence: " + name)


def deletion_plan(arm):
    """Inventory *all* files, not just scratch, without following symlinks."""
    arm = Path(arm)
    if arm.resolve() != arm or not arm.is_dir():
        raise RetentionGateError("noncanonical cleanup root")
    files, directories = [], []
    for parent, dirs, names in os.walk(arm, topdown=True, followlinks=False):
        for name in list(dirs):
            p = Path(parent) / name
            if p.is_symlink():
                dirs.remove(name)
                files.append(p)
            else:
                directories.append(p)
        for name in names:
            p = Path(parent) / name
            if p.is_symlink():
                files.append(p)
            elif not p.is_file():
                raise RetentionGateError("special file in terminal arm: " + str(p))
            elif not allowed(p.relative_to(arm).as_posix()):
                files.append(p)
    return files, sorted(directories, key=lambda p: -len(p.parts))


def prune_unlisted(arm, *, container_dead):
    arm = Path(arm).resolve()
    if container_dead() is not True:
        raise RetentionGateError("container has not terminated")
    files, directories = deletion_plan(arm)
    removed, allocated = 0, 0
    for p in files:
        if p.parent.resolve() != p.parent:
            raise RetentionGateError("cleanup parent changed")
        st = p.lstat()
        # Do not count hardlinked files as reclaimed storage.
        allocated += st.st_blocks * 512 if st.st_nlink == 1 else 0
        p.unlink()
        removed += 1
    for p in directories:
        if not any(p.iterdir()):
            p.rmdir()
    remaining, _ = deletion_plan(arm)
    if remaining:
        raise RetentionGateError("post-retirement policy audit failed")
    return {"policy": POLICY, "removed_unlisted_files": removed,
            "removed_unlisted_allocated_bytes": allocated, "policy_verified": True}


def retain_arm(arm):
    """Promote terminal products before recursively removing scratch.

    This is idempotent; it never follows symlinks out of the arm. An existing
    conflicting final file is retained separately, never overwritten.
    """
    plan = _promotion_plan(arm)
    if plan is None:
        return {"scratch_present": False, "removed": False,
                "promoted": [], "bytes_before": 0}
    promoted = [target.name for _, target in promote_finals(arm)]
    _discard_scratch(arm)
    return {"scratch_present": True, "removed": True, "promoted": promoted}


def remove_visuals(arm):
    """Remove plots from a completed arm, including failed executions.

    Walk nested diagnostic folders without following symlinks. Never remove
    scientific CSV/FASTA/JSON evidence or touch files outside the arm. The
    caller must wait until the container has terminated.
    """
    arm = Path(arm)
    if arm.is_symlink() or not arm.is_dir():
        raise ValueError(f"unsafe benchmark output: {arm}")
    root = arm.resolve()
    removed = 0
    bytes_removed = 0
    allocated_removed = 0
    for parent, dirs, files in os.walk(arm, followlinks=False):
        dirs[:] = [name for name in dirs
                   if not (Path(parent) / name).is_symlink()]
        for name in files:
            path = Path(parent) / name
            if path.suffix.lower() not in VISUAL_EXTENSIONS or path.is_symlink():
                continue
            if not path.is_file():
                continue
            _assert_inside(path, root)
            info = path.stat()
            bytes_removed += info.st_size
            allocated_removed += info.st_blocks * 512
            path.unlink()
            removed += 1
    return {"removed_images": removed, "removed_image_bytes": bytes_removed,
            "removed_image_allocated_bytes": allocated_removed}


def seal_terminal_evidence(arm, evidence, source_hashes,
                           name="terminal_evidence.json"):
    """Write a sealed receipt (payload plus raw SHA-256 sidecar) atomically."""
    arm = Path(arm)
    if arm.is_symlink() or not arm.is_dir():
        raise ValueError(f"unsafe benchmark output: {arm}")
    if Path(name).name != name:
        raise ValueError("invalid evidence filename")
    target = arm / name
    root = arm.resolve()
    sidecar = target.with_name(target.name + ".sha256")
    temporary = target.with_name("." + name + ".part")
    side_temp = sidecar.with_name("." + sidecar.name + ".part")
    for path in (target, sidecar, temporary, side_temp):
        _assert_inside(path, root)
    payload = {**evidence, "schema": RECEIPT_SCHEMA, "sealed": True,
               "source_hashes": dict(source_hashes), "sealed_at": time.time()}
    with temporary.open("x") as stream:
        json.dump(payload, stream, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    digest = _hash(temporary)
    with side_temp.open("x") as stream:
        stream.write(digest + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(target)
    side_temp.replace(sidecar)
    return target, sidecar


def _load_sealed_evidence(evidence_path, source_hashes):
    path = Path(evidence_path)
    sidecar = Path(str(path) + ".sha256")
    if not path.is_file() or not sidecar.is_file() or path.is_symlink() or sidecar.is_symlink():
        raise RetentionGateError("terminal evidence is not sealed on disk")
    if sidecar.read_text().strip() != _hash(path):
        raise RetentionGateError("terminal evidence hash mismatch")
    evidence = json.loads(path.read_text())
    if evidence.get("schema") != RECEIPT_SCHEMA or evidence.get("sealed") is not True:
        raise RetentionGateError("terminal evidence schema or seal is invalid")
    if not ("metrics" in evidence or "failure" in evidence):
        raise RetentionGateError("terminal evidence has no metrics or failure receipt")
    sealed_hashes = evidence.get("source_hashes")
    if (not isinstance(sealed_hashes, dict) or not sealed_hashes
            or any(not isinstance(value, str) or not value
                   for value in sealed_hashes.values())
            or not any(re.fullmatch(r"[0-9a-f]{64}", value)
                       for value in sealed_hashes.values())):
        raise RetentionGateError("terminal evidence has no valid source hashes")
    if source_hashes is None or sealed_hashes != dict(source_hashes):
        raise RetentionGateError("source hashes differ from the sealed receipt")
    return evidence


def _verify_metrics(metrics, root):
    """Check every scored output, whether previously collated or promoted."""
    outputs = metrics.get("outputs") if isinstance(metrics, dict) else None
    if not isinstance(outputs, dict):
        raise RetentionGateError("sealed metrics carry no per-output digests")
    checked = 0
    for name, record in outputs.items():
        if not isinstance(name, str) or Path(name).name != name or not isinstance(record, dict):
            raise RetentionGateError("invalid scored output record")
        expected = record.get("sha256")
        if expected is None and record.get("exists") is False:
            continue
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RetentionGateError(f"invalid scored output digest: {name}")
        options = [root / name] + [root / (name + suffix) for suffix in sorted(COMPRESSED_SUFFIXES)]
        candidates = [p for p in options if p.exists() or p.is_symlink()]
        if len(candidates) != 1:
            raise RetentionGateError(f"missing or ambiguous scored output: {name}")
        path = candidates[0]
        _assert_inside(path, root)
        if not path.is_file() or content_sha256(path) != expected:
            raise RetentionGateError(f"retained output changed: {name}")
        checked += 1
    return checked


def _allocated_bytes(path):
    """Allocated storage of a file in bytes, not its apparent size."""
    return Path(path).stat().st_blocks * 512


def _shared_compression_codec():
    """Load the shared lossless table codec owned by the compression workfront.

    The import is deliberately lazy: arms that never compress need no codec,
    and retention never carries a private copy of the reader or writer.
    """
    try:
        from benchmarks import compressed_tables as codec
    except ImportError:
        import compressed_tables as codec
    return codec


def compress_retained_tables(arm, *, evidence, container_dead, root=None):
    """Losslessly compress sealed final tables, keeping only a real shrink.

    This is the common post-terminal compression seam. It runs only after
    terminal evidence is sealed, source hashes are bound to that receipt and
    the container is *observed* dead, so no arm can still write the directory.
    Every candidate name is a sealed scored output; the shared codec's reader
    re-verifies its logical SHA-256 before any plain original is removed. Any
    codec, proof or digest failure leaves the original untouched (fail closed).
    The compressed variant is kept only when allocated bytes actually shrink;
    otherwise the redundant pair is dropped and a ``no_gain`` record is made.
    A verified compressed pair is left alone on replay (idempotent), and no
    archive or full-scratch copy is ever created.
    """
    dead = container_dead() if callable(container_dead) else container_dead
    if dead is not True:
        raise RetentionGateError("compression requires an observed dead container")
    if (not isinstance(evidence, dict) or evidence.get("sealed") is not True
            or evidence.get("schema") != RECEIPT_SCHEMA):
        raise RetentionGateError("compression requires sealed terminal evidence")
    sealed_hashes = evidence.get("source_hashes")
    if not isinstance(sealed_hashes, dict) or not sealed_hashes:
        raise RetentionGateError("compression requires sealed source hashes")
    metrics = evidence.get("metrics")
    if metrics is None:
        # A failure receipt has no sealed scored outputs to bind a table to.
        # Preserve its logs/finals untouched; there is nothing safe to compress.
        return {"compressed": [], "no_gain": [], "already_compressed": [],
                "logical_verified": 0, "bytes_saved": 0,
                "skipped": "no sealed metrics"}
    if not isinstance(metrics, dict) or not isinstance(metrics.get("outputs"), dict):
        raise RetentionGateError("compression requires sealed metrics")
    arm = Path(arm)
    if arm.is_symlink() or not arm.is_dir():
        raise RetentionGateError(f"unsafe benchmark output: {arm}")
    base = arm.resolve() if root is None else Path(root).resolve()
    if base != arm.resolve():
        raise RetentionGateError("compression root is not the arm directory")

    codec = _shared_compression_codec()
    outputs = metrics["outputs"]
    report = {"compressed": [], "no_gain": [], "already_compressed": [],
              "logical_verified": 0, "bytes_saved": 0}

    def _verify(name, path):
        try:
            digest, size = codec.logical_digest(path)
        except codec.TableError as exc:
            raise RetentionGateError(
                f"compression proof failed for {name}: {exc}") from exc
        if digest != outputs[name]["sha256"]:
            raise RetentionGateError(f"sealed logical digest drift for {name}")
        report["logical_verified"] += 1
        return digest, size

    for name in sorted(codec.COMPRESSIBLE_TABLES):
        record = outputs.get(name)
        if not isinstance(record, dict) or record.get("exists") is False:
            continue
        expected = record.get("sha256")
        if (not isinstance(expected, str)
                or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise RetentionGateError(f"invalid sealed digest for table: {name}")
        plain = base / name
        compressed = base / (name + codec.ZST_SUFFIX)
        meta = base / (name + codec.META_SUFFIX)
        for path in (plain, compressed, meta):
            try:
                _assert_inside(path, base)
            except (ValueError, OSError) as exc:
                raise RetentionGateError(str(exc)) from exc
            if path.exists() and path.is_symlink():
                raise RetentionGateError(
                    f"refusing symlinked compression path: {path.name}")
        has_plain, has_compressed, has_meta = (
            plain.is_file(), compressed.is_file(), meta.is_file())
        if has_meta != has_compressed:
            raise RetentionGateError(f"incomplete compression proof for {name}")
        if not has_plain and not has_compressed:
            continue
        if not has_plain:
            # Replay: the shared reader verifies the compressed pair alone.
            _verify(name, plain)
            report["already_compressed"].append(name)
            continue

        # Verify every variant with the shared reader before touching anything.
        _verify(name, plain)
        plain_alloc = _allocated_bytes(plain)
        pair_alloc = (None if not has_compressed else
                      _allocated_bytes(compressed) + _allocated_bytes(meta))
        if pair_alloc is None or pair_alloc < plain_alloc:
            try:
                codec.compress_table(plain, keep_plain=True)
                _verify(name, plain)  # shared reader checks the compressed bytes
                pair_alloc = (_allocated_bytes(compressed)
                              + _allocated_bytes(meta))
            except Exception:
                # Remove only a pair created in this call. The plain original
                # is never deleted on a proof or codec failure.
                if meta.is_file():
                    meta.unlink()
                if compressed.is_file():
                    compressed.unlink()
                raise
        if pair_alloc < plain_alloc:
            codec.compress_table(plain, keep_plain=False)
            report["compressed"].append(name)
            report["bytes_saved"] += plain_alloc - pair_alloc
        else:
            # No real allocated shrink: keep the original, drop the redundant
            # pair. Both variants were proven logically identical above.
            meta.unlink()
            compressed.unlink()
            report["no_gain"].append({
                "name": name, "plain_bytes": plain_alloc,
                "compressed_bytes": pair_alloc})
    return report


def preserve_mapping_diagnostics(arm, source_hashes):
    """Retain a small source-bound aggregate, never the SAM itself."""
    from benchmarks.assembler_bench.sam_metrics import summarize_sam
    arm = Path(arm)
    target = arm / "mapping_diagnostics.json"
    sidecar = arm / "mapping_diagnostics.json.sha256"
    if target.exists() or target.is_symlink() or sidecar.exists() or sidecar.is_symlink():
        previous = _load_sealed_evidence(target, source_hashes)
        if not isinstance(previous.get("mapping"), dict):
            raise RetentionGateError("invalid mapping diagnostic seal")
        return
    sam = arm / "scratch" / "temp.sam"
    frame = sam.with_name(sam.name + ".zst")
    if not sam.is_file() and not frame.is_file():
        return
    if sam.is_symlink() or frame.is_symlink():
        raise RetentionGateError("unsafe SAM diagnostic source")
    mapping = summarize_sam(sam)
    # A failed or incomplete SAM has an explicit invalid result. Do not
    # manufacture a numerical value for that case.
    seal_terminal_evidence(arm, {"metrics": {"outputs": {}},
                                 "mapping": mapping}, source_hashes,
                           name=target.name)


def terminal_retire(arm, *, evidence_path, container_dead, source_hashes=None,
                    compress_tables=True):
    """Common fail-closed terminal scratch retirement policy.

    Deletion happens only after the container is observed dead, terminal
    evidence is sealed and hashed on disk, source hashes match that receipt,
    and every scored retained file still matches its sealed digest. A failure
    receipt is sufficient evidence for a failed arm: its logs and final data
    are preserved while disposable scratch and visuals are still reclaimed.
    Disposable scratch is never archived by routine terminal retirement.
    """
    arm = Path(arm)
    if arm.is_symlink() or not arm.is_dir():
        raise RetentionGateError(f"unsafe benchmark output: {arm}")
    dead = container_dead() if callable(container_dead) else container_dead
    if dead is not True:
        raise RetentionGateError("container has not terminated")
    root = arm.resolve()
    evidence_path = _assert_inside(evidence_path, root)
    _assert_inside(Path(str(evidence_path) + ".sha256"), root)
    evidence = _load_sealed_evidence(evidence_path, source_hashes)
    verify_policy_evidence(evidence, evidence_path, root)
    native_count = verify_native_artifacts(arm, evidence, include_scratch=True)
    report = {"scratch_present": (arm / "scratch").exists(),
              "retired": False, "promoted": [], "verified_outputs": 0,
              "removed_images": 0, "archived": False}
    if native_count is not None:
        report["verified_native_outputs"] = native_count
    if not report["scratch_present"]:
        if "metrics" in evidence:
            report["verified_outputs"] = _verify_metrics(evidence["metrics"], root)
        visuals = remove_visuals(arm)
        report.update(visuals)
        if compress_tables:
            # Still gated by the dead probe and sealed receipt checked above.
            report["compression"] = compress_retained_tables(
                arm, evidence=evidence, container_dead=dead, root=root)
        report.update(prune_unlisted(root, container_dead=lambda: (
            container_dead() if callable(container_dead) else container_dead)))
        return report
    promoted = []
    try:
        promoted = promote_finals(arm)
        verify_native_artifacts(arm, evidence)
        if "metrics" in evidence:
            report["verified_outputs"] = _verify_metrics(
                evidence["metrics"], root)
        preserve_mapping_diagnostics(arm, source_hashes)
        report["retired"] = _discard_scratch(arm)
    except Exception:
        # Never leave a half-promoted arm: put final files back in scratch.
        # Digest verification decompresses finals, so a corrupt or truncated
        # compressed table can raise a codec error (LZMAError, zlib.error,
        # EOFError) that is not an OSError/ValueError. Rollback must cover any
        # failure after promotion; the original exception is re-raised so the
        # caller still sees the exact diagnostic.
        _rollback_promotion(promoted)
        raise
    report["promoted"] = [target.name for _, target in promoted]
    report.update(remove_visuals(arm))
    if compress_tables:
        # Scratch is gone and the container was observed dead before any
        # codec runs; re-verify the sealed logical digests afterwards so a
        # compression change can never alter scientific evidence.
        report["compression"] = compress_retained_tables(
            arm, evidence=evidence, container_dead=dead, root=root)
        if "metrics" in evidence:
            report["verified_outputs"] = _verify_metrics(
                evidence["metrics"], root)
    report.update(prune_unlisted(root, container_dead=lambda: (
        container_dead() if callable(container_dead) else container_dead)))
    verify_native_artifacts(arm, evidence)
    if "metrics" in evidence:
        _verify_metrics(evidence["metrics"], root)
    return report


def _candidate_arms(root):
    """Only the known run/sample/assembler hierarchy; never project code."""
    root = Path(root)
    if not (root / "results.jsonl").is_file() or root.is_symlink():
        return
    for run in root.iterdir():
        if not run.is_dir() or run.is_symlink():
            continue
        if not re.fullmatch(r"[0-9]+-[0-9]+", run.name):
            continue
        for sample in run.iterdir():
            if not sample.is_dir() or sample.is_symlink():
                continue
            for arm in sample.iterdir():
                if (arm.name in ARM_NAMES and arm.is_dir()
                        and not arm.is_symlink()
                        and (arm / "scratch").is_dir()):
                    yield arm


def result_roots(workspace):
    """Discover only result directories with a JSONL evidence manifest."""
    workspace = Path(workspace)
    if not workspace.is_dir() or workspace.is_symlink():
        raise ValueError("workspace is not a normal directory")
    for entry in workspace.iterdir():
        if not entry.is_dir() or entry.is_symlink():
            continue
        if not entry.name.startswith(("ivanka-", "micall-")):
            continue
        if (entry / "results.jsonl").is_file():
            yield entry
        for nested in entry.iterdir():
            if (nested.is_dir() and not nested.is_symlink()
                    and (nested / "results.jsonl").is_file()):
                yield nested


def clean_workspace(workspace, apply=False):
    """Inventory candidate scratch only; never infer terminal liveness from paths."""
    roots = list(result_roots(workspace))
    arms = [arm for root in roots for arm in _candidate_arms(root)]
    report = {"workspace": str(Path(workspace).resolve()),
              "mode": "apply" if apply else "dry_run",
              "results_roots": len(roots), "scratch_directories": len(arms),
              "retired": 0, "errors": [], "promoted_files": 0,
              "retired_results_roots": []}
    if apply:
        report["errors"].append(
            "workspace-wide deletion cannot attest terminal liveness; "
            "use terminal_retire or the source-attested migration tool")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("/workspace"))
    parser.add_argument("--apply", action="store_true",
                        help="Refuse unsafe legacy bulk deletion; use an attested migration")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    report = clean_workspace(args.workspace, args.apply)
    compact = {key: value for key, value in report.items()
               if key != "retired_results_roots"}
    print(json.dumps(compact, sort_keys=True))
    if args.report:
        with args.report.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

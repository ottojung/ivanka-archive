"""Lossless atomic benchmark snapshot on the dedicated benchmark-data branch.

Only this module writes that branch. Source commits and benchmark worktrees
remain independent. Each update is a signed root commit with a single gzip
bundle; an exact-ref lease protects competing writers.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from . import run_storage

REF = "refs/heads/benchmark-data"
REMOTE = "git@github.com:ottojung/ivanka.git"
FILENAME = "snapshot.gz"
SCHEMA = "ivanka.assembler-bench.branch-snapshot.v1"
SIGNER = "08AF2726387BD4A4C87DF1821BEDDF96D7B1BA2B"
MAX_COMPRESSED = 90 * 1024 * 1024
MAX_DECODED = 512 * 1024 * 1024
ASSETS = (
    "runs.json", "history.json", "mapping-diagnostics.json",
    "assembler-evidence.json", "container-image-ids.json",
    "live-fork-attestation.json", "resource-policy.json",
)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def pack(files):
    if set(files) != set(ASSETS):
        raise ValueError("incomplete public assets")
    entries = {}
    for name in ASSETS:
        value = files[name]
        if not isinstance(value, bytes) or not value:
            raise ValueError("invalid asset bytes: " + name)
        json.loads(value.decode("utf-8"))
        entries[name] = {"bytes": len(value), "sha256": digest(value)}
    header = json.dumps({"schema": SCHEMA, "assets": entries},
                        separators=(",", ":")).encode() + b"\n"
    payload = header + b"".join(files[name] for name in ASSETS)
    if len(payload) > MAX_DECODED:
        raise ValueError("benchmark snapshot exceeds decoded limit")
    frame = gzip.compress(payload, compresslevel=4, mtime=0)
    if len(frame) > MAX_COMPRESSED:
        raise ValueError("snapshot exceeds GitHub raw file size budget")
    return frame


def unpack(frame):
    if not 0 < len(frame) <= MAX_COMPRESSED:
        raise ValueError("invalid compressed snapshot size")
    with gzip.GzipFile(fileobj=io.BytesIO(frame)) as stream:
        raw = stream.read(MAX_DECODED+1)
    if len(raw) > MAX_DECODED:
        raise ValueError("invalid decoded snapshot size")
    header, sep, body = raw.partition(b"\n")
    if not sep or len(header) > 16384:
        raise ValueError("invalid snapshot header")
    doc = json.loads(header)
    entries = doc["assets"]
    if doc["schema"] != SCHEMA or set(entries) != set(ASSETS):
        raise ValueError("invalid snapshot schema or assets")
    result = {}
    offset = 0
    for name in ASSETS:
        entry = entries[name]
        count = entry["bytes"]
        if type(count) is not int or count <= 0 or count > len(body)-offset:
            raise ValueError("invalid asset length: " + name)
        value = body[offset:offset+count]
        if digest(value) != entry["sha256"]:
            raise ValueError("asset digest mismatch: " + name)
        json.loads(value.decode("utf-8"))
        result[name] = value
        offset += count
    if offset != len(body):
        raise ValueError("unexpected trailing snapshot bytes")
    return result


def prepare(site):
    from .site_build import validate_public_site
    from .public_vocabulary import scan_tree
    site = Path(site)
    validate_public_site(site)
    if scan_tree(site):
        raise ValueError("public vocabulary validation failed")
    files = {"runs.json": run_storage.read_bytes(site)}
    for name in ASSETS[1:]:
        path = site / "data" / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("unsafe public asset path")
        files[name] = path.read_bytes()
    return pack(files)


def restore(frame, site):
    files = unpack(frame)
    data = Path(site) / "data"
    data.mkdir(exist_ok=False)
    for name, value in files.items():
        if name == "runs.json":
            (data / "runs.json.gz").write_bytes(gzip.compress(value, compresslevel=4, mtime=0))
        else:
            (data / name).write_bytes(value)


class Branch:
    """A disposable bare repository, isolated from all source refs."""
    def __init__(self, directory, remote=REMOTE):
        self.directory = Path(directory)
        self.remote = remote
        self.git("init", "--bare", "--quiet")

    def git(self, *args, data=None):
        return subprocess.run(["git", "-C", str(self.directory), *args],
                              input=data, stdout=subprocess.PIPE, check=True).stdout

    def tip(self):
        rows = self.git("ls-remote", "--refs", self.remote, REF).decode().splitlines()
        if not rows:
            return None
        if len(rows) != 1:
            raise ValueError("ambiguous data branch")
        sha, ref = rows[0].split("\t")
        if ref != REF or len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("invalid data branch tip")
        return sha

    def verify(self, sha):
        p = subprocess.run(["git", "-C", str(self.directory), "verify-commit", "--raw", sha],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        if not any(line.split()[2:3] == [SIGNER.encode()]
                   for line in p.stderr.splitlines()
                   if line.startswith(b"[GNUPG:] VALIDSIG ")):
            raise ValueError("unexpected benchmark data signer")
        if any(line.startswith(b"parent ") for line in self.git("cat-file", "commit", sha).split(b"\n\n",1)[0].splitlines()):
            raise ValueError("data branch must be a root commit")
        rows = self.git("ls-tree", "-z", sha).split(b"\0")
        if len(rows) != 2 or rows[1] or not rows[0].startswith(b"100644 blob ") or not rows[0].endswith(b"\t"+FILENAME.encode()):
            raise ValueError("unexpected data branch tree")

    def read(self, sha):
        if sha is None:
            return None
        self.git("fetch", "--quiet", "--depth=1", "--no-tags", self.remote, REF)
        actual = self.git("rev-parse", "FETCH_HEAD").decode().strip()
        if actual != sha:
            raise ValueError("data branch advanced; retry from fresh snapshot")
        self.verify(sha)
        return self.git("show", sha+":"+FILENAME)

    def publish(self, frame, expected):
        if self.tip() != expected:
            raise ValueError("data branch advanced; refuse stale publication")
        old = self.read(expected)
        if old is not None and unpack(old) == unpack(frame):
            return expected
        blob = self.git("hash-object", "-w", "--stdin", data=frame).decode().strip()
        tree = self.git("mktree", data=f"100644 blob {blob}\t{FILENAME}\n".encode()).decode().strip()
        message = ("Publish validated Assembler Bench data snapshot\n\n"
                   "Co-authored-by: Ivanka Benchmark Publisher <ivanka-bench-publisher@marceline-dev>\n")
        sha = self.git("-c", "user.name=Otto Jung", "-c", "user.email=otto.jung@vauplace.com",
                       "-c", "user.signingkey="+SIGNER+"!", "commit-tree", "-S", tree,
                       data=message.encode()).decode().strip()
        self.verify(sha)
        self.git("push", "--force-with-lease="+REF+":"+(expected or ""), self.remote, sha+":"+REF)
        if self.tip() != sha or self.read(sha) != frame:
            raise ValueError("data branch readback differs")
        return sha


def stage(branch, source, destination, prior):
    from .site_build import validate_public_site
    source, destination, prior = Path(source), Path(destination), Path(prior)
    if destination.exists() or prior.exists():
        raise ValueError("staging destination already exists")
    sha = branch.tip()
    frame = branch.read(sha)
    if frame is None:
        raise ValueError("data branch absent; explicit validated bootstrap required")
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("data"))
    restore(frame, destination)
    validate_public_site(destination)
    prior.write_text((sha or "absent")+"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "publish"))
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--prior", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ivanka-benchmark-data-") as directory:
        branch = Branch(directory)
        if args.action == "stage":
            if args.stage is None:
                parser.error("stage requires --stage")
            stage(branch, args.site, args.stage, args.prior)
        else:
            expected = args.prior.read_text().strip()
            if expected == "absent":
                expected = None
            sha = branch.publish(prepare(args.site), expected)
            print("VERIFIED_BENCHMARK_DATA_BRANCH", sha, flush=True)


if __name__ == "__main__":
    main()

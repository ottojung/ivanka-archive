"""Validate unqualified job and rooted Podman store before process spawn."""
import configparser
import hashlib
import json
from pathlib import Path

from assembler_bench.exploratory_policy import checked, eligible


def prepare(registry_path, baseline_path, tool, mode, argv, reserve_bytes):
    reg = checked(registry_path)
    base = json.loads(Path(baseline_path).read_text())
    # Founder Intent 018: reserve_bytes is legacy/ignored, never an admission gate.
    del reserve_bytes
    row = next((x for x in reg["candidates"] if x["id"] == tool), None)
    if (row is None or mode not in ("build", "pilot") or not argv
            or (mode == "build" and row["status"] != "source-pinned")
            or (mode == "pilot" and not eligible(reg, tool))
            or any(a in ("--detach", "-d") for a in argv)):
        raise ValueError("not an admissible bounded nonqualifying job")
    root = Path(base["root"])
    storage = root / "storage.conf"
    store = Path(base["image_store"]).resolve()
    workspace = Path(base["workspace"]).resolve()
    if (base.get("schema") != "ivanka.exploratory.storage-baseline.v1"
            or root.resolve() != root
            or store != Path(reg["policy"]["dedicated_image_store_root"]).resolve()
            or base.get("image_store") != str(store)
            or base.get("workspace") != str(workspace)
            or base.get("root") != str(root.resolve())
            or storage != Path(reg["policy"]["dedicated_podman_storage_conf"])
            or hashlib.sha256(Path(baseline_path).read_bytes()).hexdigest()
            != reg["storage_baseline_sha256"]
            or base.get("frozen_manifest_sha256")
            != reg["policy"]["frozen_seven_manifest_sha256"]
            or base.get("active_job") is not None):
        raise ValueError("wrong project storage or changed disk baseline")
    paths = [root.resolve(), store, workspace]
    if not all(p.is_dir() for p in paths):
        raise ValueError("missing measured directory")
    if len({p.stat().st_dev for p in paths}) != 1:
        raise ValueError("exploration paths are not on the shared filesystem")
    policy = configparser.ConfigParser()
    if not policy.read(storage) or {k: v.strip("\"'") for k, v in policy["storage"].items()} != {
            "driver": "overlay", "graphroot": str(store / "store"),
            "runroot": str(store / "run")}:
        raise ValueError("invalid dedicated-only container storage config")
    cfg = {"registry": reg, "baseline": base, "root": root,
           "image_store": base["image_store"], "workspace": base["workspace"],
           "rss_bytes": reg["policy"]["max_sampled_process_tree_rss_bytes"],
           "wall_seconds": reg["policy"]["max_container_wall_seconds"]}
    return root, base, reg, cfg

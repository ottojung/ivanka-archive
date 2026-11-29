"""Source-only, reviewable Unicycler image-binding cutover helpers.

These helpers never touch live roots on import. The coordinator executes them
only inside a named boundary. Original receipts, frozen data, image store and
qualification state are never rewritten; a promotion changes exactly one
private pilot registry row and rewrites the derived checkpoint with the same
completed receipt IDs under the new plan digest.
"""
import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path

from . import px_cohort_scheduler as sched

EXPECTED_DIGEST = (
    "7eded2788631859bb0fbe6b6f84f3d28e12d0546e0b11dd5a019b72e1ec4c411")
TOOL = "unicycler"
PROMOTION_SCHEMA = "ivanka.px.unicycler.registry-promotion.v1"
ROLLBACK_SCHEMA = "ivanka.px.unicycler.cutover-rollback.v1"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_bytes())


def atomic_write_bytes(path, data):
    """Same-directory temp + fsync + os.replace; never truncate in place."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        prefix="." + target.name + ".cutover-", dir=str(target.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        directory = os.open(str(target.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return digest(target)


def atomic_json(path, document):
    """Write one reviewed document atomically, never in place."""
    target = Path(path)
    blob = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
    return atomic_write_bytes(target, blob)


def registry_promotion_plan(active, staged):
    """Describe the one-row promotion; fail closed on any wider registry drift."""
    old, new = read_json(active), read_json(staged)
    if old.get("policy") != new.get("policy"):
        raise ValueError("cutover registry policy drift")
    old_ids = {x["id"] for x in old.get("candidates", [])}
    new_ids = {x["id"] for x in new.get("candidates", [])}
    if old_ids != new_ids:
        raise ValueError("candidate roster drift")
    changed = []
    for item in old["candidates"]:
        updated = next(x for x in new["candidates"] if x["id"] == item["id"])
        if item != updated:
            changed.append(item["id"])
    if changed != [TOOL]:
        raise ValueError("registry promotion changes more than unicycler: "
                         + ",".join(changed))
    before = next(x for x in old["candidates"] if x["id"] == TOOL)
    after = next(x for x in new["candidates"] if x["id"] == TOOL)
    if (before.get("status") != "source-pinned"
            or before.get("image_sha256") is not None
            or after.get("status") not in ("image-pinned", "pilot", "benchmarked")
            or after.get("image_sha256") != EXPECTED_DIGEST):
        raise ValueError("unicycler promotion identity drift")
    if (not isinstance(after.get("image_evidence"), dict)
            or not isinstance(after.get("pilot_evidence"), dict)):
        raise ValueError("promotion lacks image and pilot evidence bindings")
    return {"schema": PROMOTION_SCHEMA, "tool": TOOL,
            "active_sha256": digest(active), "staged_sha256": digest(staged),
            "image_sha256": EXPECTED_DIGEST}


def apply_registry_promotion(active, staged, backup, plan=None):
    """Back up the active registry, then atomically install the staged one."""
    result = plan or registry_promotion_plan(active, staged)
    backup = Path(backup)
    atomic_write_bytes(backup, Path(active).read_bytes())
    atomic_write_bytes(active, Path(staged).read_bytes())
    result = copy.deepcopy(result)
    result["backup_sha256"] = digest(backup)
    result["installed_sha256"] = digest(active)
    return result


def checkpoint_matches_registry(root, registry, source, *, build=None):
    """Fail closed unless the checkpoint plan is the ACTIVE registry's plan."""
    root = Path(root)
    state = read_json(sched.checkpoint_path(root))
    if state.get("schema") != sched.CHECKPOINT_SCHEMA:
        raise ValueError("checkpoint schema drift")
    plan = (build or sched.build_plan)(registry, source, root)
    return state.get("plan_sha256") == sched._plan_digest(plan)


def reconcile_checkpoint(root, registry, source, backup, *, active_registry,
                         build=None):
    """Rebind the derived checkpoint after promotion, preserving receipts.

    The checkpoint's completed receipt IDs are the resume authority. They are
    carried forward verbatim; no attempt index is reset and no receipt is
    edited. Before rebinding, the old plan digest must match the pre-promotion
    ACTIVE registry plan; a stale checkpoint fails closed.
    """
    root = Path(root)
    path = sched.checkpoint_path(root)
    previous = read_json(path)
    if previous.get("schema") != sched.CHECKPOINT_SCHEMA:
        raise ValueError("checkpoint schema drift")
    if not checkpoint_matches_registry(
            root, active_registry, source, build=build):
        raise ValueError("checkpoint plan does not match active registry")
    plan = (build or sched.build_plan)(registry, source, root)
    new_digest = sched._plan_digest(plan)
    known = set(plan.get("accepted_ids", [])) | {
        sched.receipt_id(arm) for arm in plan["pending"]}
    completed = list(previous.get("completed", []))
    if not set(completed) <= known:
        raise ValueError("checkpoint completed receipt no longer known")
    backup = Path(backup)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    state = {"schema": sched.CHECKPOINT_SCHEMA,
             "plan_sha256": new_digest, "completed": completed}
    atomic_json(path, state)
    return {"schema": ROLLBACK_SCHEMA + "-checkpoint",
            "old_plan_sha256": previous["plan_sha256"],
            "new_plan_sha256": new_digest,
            "completed_preserved": len(completed),
            "backup_sha256": digest(backup)}


def restore_from_backup(target, backup, expected_sha256=None):
    """Restore one exact reviewed artifact from its named backup.

    ``expected_sha256`` is the trusted digest recorded when the backup was
    made; a tampered backup fails closed even if target now matches it.
    """
    target, backup = Path(target), Path(backup)
    expected = digest(backup)
    if expected_sha256 is not None and expected != expected_sha256:
        raise ValueError("rollback backup digest drift")
    if digest(target) == expected:
        return expected
    atomic_write_bytes(target, backup.read_bytes())
    if digest(target) != expected:
        raise ValueError("rollback did not restore exact backup bytes")
    return expected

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


def atomic_bytes(path, data):
    """Publish exact reviewed bytes by rename; readers never see a partial file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".cutover-tmp")
    temporary.write_bytes(data)
    os.replace(temporary, target)
    return digest(target)


def atomic_json(path, document):
    """Write one reviewed document atomically, never in place."""
    return atomic_bytes(
        path, (json.dumps(document, indent=2, sort_keys=True) + "\n").encode())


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
    active_bytes = Path(active).read_bytes()
    staged_bytes = Path(staged).read_bytes()
    atomic_bytes(backup, active_bytes)
    atomic_bytes(active, staged_bytes)
    result = copy.deepcopy(result)
    result["backup_sha256"] = digest(backup)
    result["installed_sha256"] = digest(active)
    return result


def reconcile_checkpoint(root, registry, source, backup, *, build=None,
                         prepromotion_registry=None):
    """Rebind the derived checkpoint after promotion, preserving receipts.

    The checkpoint's completed receipt IDs are the resume authority. They are
    carried forward verbatim; no attempt index is reset and no receipt is
    edited. The old checkpoint is backed up before the atomic replacement.
    The coordinator supplies ``prepromotion_registry`` (the registry promotion
    backup); reconciliation then fails closed unless the carried-forward old
    plan digest is the plan derived from that pre-promotion active registry.
    """
    root = Path(root)
    path = sched.checkpoint_path(root)
    previous = read_json(path)
    if previous.get("schema") != sched.CHECKPOINT_SCHEMA:
        raise ValueError("checkpoint schema drift")
    build = build or sched.build_plan
    plan = build(registry, source, root)
    new_digest = sched._plan_digest(plan)
    if prepromotion_registry is not None:
        old_plan = build(prepromotion_registry, source, root)
        if sched._plan_digest(old_plan) != previous["plan_sha256"]:
            raise ValueError(
                "checkpoint plan digest does not match pre-promotion registry")
    known = set(plan.get("accepted_ids", [])) | {
        sched.receipt_id(arm) for arm in plan["pending"]}
    completed = list(previous.get("completed", []))
    if not set(completed) <= known:
        raise ValueError("checkpoint completed receipt no longer known")
    atomic_bytes(backup, path.read_bytes())
    state = {"schema": sched.CHECKPOINT_SCHEMA,
             "plan_sha256": new_digest, "completed": completed}
    atomic_json(path, state)
    return {"schema": ROLLBACK_SCHEMA + "-checkpoint",
            "old_plan_sha256": previous["plan_sha256"],
            "new_plan_sha256": new_digest,
            "completed_preserved": len(completed),
            "backup_sha256": digest(backup)}


def restore_from_backup(target, backup):
    """Restore one exact reviewed artifact from its named backup."""
    target, backup = Path(target), Path(backup)
    expected = digest(backup)
    if digest(target) == expected:
        return expected
    atomic_bytes(target, backup.read_bytes())
    if digest(target) != expected:
        raise ValueError("rollback did not restore exact backup bytes")
    return expected

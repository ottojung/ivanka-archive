"""Inert executable integration for the NONQUALIFYING PX cohort.

Nothing here starts a worker on import. ``run_guarded`` delegates each single
case to the merged PR411 launcher under its exclusive lock. The supervisor
wires these helpers together only after image-agent handoff releases the PX
worker; no live process is started by importing or testing this module.
"""
import argparse
import csv
import json
import os
import secrets
import subprocess
from pathlib import Path

from . import exploratory_policy, job_temp, px_metrics, px_retention
from . import px_remap_dispatch
from . import px_cohort_scheduler as sched
from . import px_supervisor as sup
from .exploratory_runtime import launch
from . import px_timing_semantics as timing
from .px_ram_semantics import (METHOD_KEY, SCOPE_KEY, VERSION_KEY, attested)

PHYSICAL_ROOT = Path("/workspace/denovo-example-io-1")
PHYSICAL_MANIFEST = PHYSICAL_ROOT / "manifest.tsv"
SYNTHETIC_ROOT = Path("/workspace/ivanka-synthetic-abundance15-464-20261117")
TIMER = Path(__file__).resolve().parents[2] / "benchmarks/inside_container_timing.py"
RESERVE_BYTES = 1024**3
# Only read-pair mounts and the in-container timer enter an assembler.
REFERENCE_TOKENS = ("truth", "hidden", "hxb2", "reference", "subtype", "panel")


def load_physical(root=PHYSICAL_ROOT, expected_sha=None):
    """Derive R001..R198 from the original manifest's sorted sample names."""
    manifest = Path(root) / "manifest.tsv"
    expected = expected_sha or sched.PHYSICAL_MANIFEST_SHA256
    if sched.sha256_file(manifest) != expected:
        raise ValueError("original physical manifest SHA256 changed")
    with manifest.open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    ids = [row["sample"] for row in rows]
    if len(ids) != sched.PHYSICAL_COUNT or len(set(ids)) != len(ids):
        raise ValueError("physical manifest is not the frozen 198-case cohort")
    aliases = sched.canonical_aliases(ids, "physical")
    cases = []
    # Dispatch in canonical source-ID order, never the arbitrary TSV row order.
    for sample in sorted(ids):
        folder = Path(root) / "samples" / sample
        r1 = folder / (sample + "_L001_R1_001.fastq.gz")
        r2 = folder / (sample + "_L001_R2_001.fastq.gz")
        if not r1.is_file() or not r2.is_file():
            raise ValueError("original physical read pair is missing: " + sample)
        cases.append(sched.CasePair(sample, aliases[sample], "physical", r1, r2))
    return cases


def load_synthetic(root=SYNTHETIC_ROOT, cohort=None, expected_sha=None):
    """Derive H001..H464 from sorted v6 case IDs; never read hidden truth."""
    source = Path(cohort or sched.SYNTHETIC_COHORT)
    if sched.sha256_file(source) != (expected_sha or sched.SYNTHETIC_COHORT_SHA256):
        raise ValueError("original v6 cohort SHA256 changed")
    records = json.loads(source.read_bytes())["cases"]
    ids = [item["id"] for item in records]
    if len(ids) != sched.SYNTHETIC_COUNT or len(set(ids)) != len(ids):
        raise ValueError("v6 cohort is not the frozen 464-case cohort")
    aliases = sched.canonical_aliases(ids, "synthetic")
    cases = []
    # Synthetic order follows canonical source-ID aliases as well.
    for case_id in sorted(ids):
        reads = Path(root) / case_id / "reads"
        r1, r2 = reads / "R1.fastq.gz", reads / "R2.fastq.gz"
        if not r1.is_file() or not r2.is_file():
            raise ValueError("original synthetic read pair is missing: " + case_id)
        cases.append(sched.CasePair(case_id, aliases[case_id], "synthetic", r1, r2))
    return cases


def load_cohort(root=PHYSICAL_ROOT, synthetic_root=SYNTHETIC_ROOT):
    """One source covering 198 physical then 464 synthetic read-only pairs."""
    return sched.CohortSource(
        load_physical(root),
        load_synthetic(synthetic_root),
        physical_manifest=Path(root) / "manifest.tsv",
        synthetic_cohort=sched.SYNTHETIC_COHORT,
    )


def _reads_mount(case):
    reads = Path(case.r1).resolve().parent
    if reads != Path(case.r2).resolve().parent:
        raise ValueError("paired reads must share one read-only mount")
    return reads


def _pinned_image_inventory(storage_conf):
    """Read-only exact inventory from the one Podman store PX policy allows."""
    conf = Path(storage_conf).resolve(strict=True)
    env = {**os.environ, "CONTAINERS_STORAGE_CONF": str(conf)}
    result = subprocess.run(
        ["podman", "images", "--no-trunc", "--format",
         "{{.ID}}\t{{json .RepoDigests}}"],
        env=env, check=True, text=True, capture_output=True, timeout=30)
    inventory = []
    for line in result.stdout.splitlines():
        image_id, _, digests = line.partition("\t")
        image_id = image_id.removeprefix("sha256:")
        if not sched.SHA256.fullmatch(image_id):
            raise ValueError("invalid local image identifier in pinned store")
        inventory.append((image_id, frozenset(json.loads(digests))))
    return inventory


def resolve_image_id(image, *, inventory=None, storage_conf=None):
    """Resolve a source-bound manifest digest to its exact local image ID.

    Legacy rows already pin local image IDs. Canonical receipts may instead
    bind an immutable manifest digest (``image@sha256:...``). Podman cannot
    run a bare digest with ``--pull=never``, so map only an exact RepoDigest
    match in the pinned store; never substitute, relabel or rewrite the
    registry identity or prior observations.
    """
    if not sched.SHA256.fullmatch(image or ""):
        raise ValueError("PX run requires a source-bound image identity")
    if inventory is None:
        if storage_conf is None:
            raise ValueError("pinned Podman storage config is required")
        inventory = _pinned_image_inventory(storage_conf)
    manifest = "sha256:" + image
    by_id = [image_id for image_id, _ in inventory if image_id == image]
    by_digest = list(dict.fromkeys(
        image_id for image_id, digests in inventory
        if any(value == manifest or value.endswith("@" + manifest)
               for value in digests)))
    if by_id:
        if by_digest and set(by_id) != set(by_digest):
            raise ValueError("image identity is ambiguous in pinned store")
        return image
    if len(by_digest) != 1:
        raise ValueError("source image digest not uniquely bound in pinned store")
    return by_digest[0]


def micall_argv(tool, image, case, output_dir, *, timeout=2400,
                image_resolver=None, threads=2):
    """Build the exact foreground Podman+MiCall argv for one case."""
    if tool not in exploratory_policy.EXPERIMENTAL:
        raise ValueError("unregistered PX explorer cannot be executed")
    if not sched.SHA256.fullmatch(image or ""):
        raise ValueError("PX run requires a source-bound image digest")
    local_image = image_resolver(image) if image_resolver else image
    if not sched.SHA256.fullmatch(local_image or ""):
        raise ValueError("resolved image identity is not a 64-hex local ID")
    if type(threads) is not int or threads <= 0:
        raise ValueError("invalid resource profile CPU count")
    argv = [
        "podman", "run", "--rm", "--pull=never", "--userns=host", f"--cpus={threads}",
        "--name", "px-" + tool + "-" + secrets.token_hex(8),
        "--timeout", str(timeout),
        "-v", f"{_reads_mount(case)}:/reads:ro",
        "-v", f"{Path(output_dir).resolve()}:/results:rw",
        "-v", f"{TIMER}:/ivanka-timer.py:ro",
        "--entrypoint", "/opt/venv/bin/python", local_image,
        "/ivanka-timer.py", "/results/timing.json",
        "micall", "analyze", "sample",
        "/reads/" + Path(case.r1).name, "/reads/" + Path(case.r2).name,
        "/results", "--denovo", "--keep_scratch", "--all_projects",
    ]
    assert_reference_blind(argv)
    return argv


def assert_reference_blind(argv):
    """Fail closed if truth/reference leaves the independent scorer."""
    for token in argv:
        if any(word in str(token).lower() for word in REFERENCE_TOKENS):
            raise ValueError("reference or truth path in assembler argv")


def final_max(output_dir):
    """Locate MiCall's frozen final MAX artifact, never a raw contig."""
    root = Path(output_dir)
    for candidate in (root / sched.MAX_ARTIFACT,
                      root / "scratch" / sched.MAX_ARTIFACT):
        if candidate.is_file():
            return candidate
    return None


def _timing_evidence(output_dir):
    """Return ``(seconds, sealed proof)`` from the pinned in-container clock.

    An unpinned timer record cannot attest a comparable runtime even when a
    launcher reported success; the arm then fails closed instead of publishing
    an unlabeled duration.
    """
    if not timing.timer_is_pinned(TIMER):
        return None
    clock = Path(output_dir) / "timing.json"
    if not clock.is_file():
        return None
    return timing.parse_clock(clock.read_bytes())


def classify(state):
    """Map launcher terminal states into bounded receipt failure reasons."""
    if state.get("status") == "finished":
        return "success"
    reason = state.get("reason")
    if reason == "disk_limit":
        return "disk_stop"
    if reason in sched.FAILURE_REASONS:
        return reason
    return "error"


def _verify_case_binding(arm, case):
    """Never attribute an execution or diagnostic to a different input pair."""
    if case.alias != arm["alias"] or case.cohort != arm["cohort"]:
        raise ValueError("PX case identity differs from dispatched arm")
    hashes = case.input_hashes()
    if hashes != arm["input_sha256"]:
        raise ValueError("PX input hash differs from dispatched arm")
    return hashes


def run_guarded(registry, baseline, arm, case, output_dir, operate,
                reserve_bytes=RESERVE_BYTES, image_resolver=None, parallel_request=None):
    """Delegate ONE case to the locked launcher; never loop over a cohort."""
    _verify_case_binding(arm, case)
    report = {"alias": arm["alias"], "cohort": arm["cohort"],
              "input_sha256": arm["input_sha256"]}
    argv = micall_argv(arm["tool_id"], arm["image_sha256"], case,
                       output_dir, image_resolver=image_resolver,
                       threads=2 if parallel_request is None else parallel_request.profile.threads)
    extra = {} if parallel_request is None else {"parallel_request": parallel_request}
    state = operate(registry, baseline, arm["tool_id"], "pilot", argv,
                    reserve_bytes, **extra)
    # A changed input invalidates attribution even if the container reported
    # success. Preserve its raw artifacts; do not create a terminal science
    # receipt or silently retry a different source.
    _verify_case_binding(arm, case)
    outcome = classify(state)
    report["runner_receipt_sha256"] = state.get("log_sha256")
    cleanup = state.get("pilot_cleanup")
    if (isinstance(cleanup, dict) and "pilot_cleanup_error" not in state
            and cleanup.get("fresh_absence_check") is True
            and sched.SHA256.fullmatch(cleanup.get("pilot_container_id") or "")):
        report["retention_container_id"] = cleanup["pilot_container_id"]
    report["peak_rss"] = state.get("peak_rss")
    if state.get("kernel_accounting") is not None:
        report["kernel_accounting"] = state["kernel_accounting"]
    # Only a complete, bound whole-container attestation may travel into the
    # immutable receipt. Legacy or partial labels stay unattested and keep the
    # established publication semantics for older arms.
    if attested(state):
        report.update({key: state[key] for key in
                       (METHOD_KEY, VERSION_KEY, SCOPE_KEY)})
    if outcome != "success":
        report.update(outcome="failure", failure_reason=outcome)
        if outcome == "observed_rss_limit" and state.get("resource_stop_observation"):
            report["resource_stop_observation"] = state["resource_stop_observation"]
        return report
    artifact = final_max(output_dir)
    if artifact is None:
        report.update(outcome="failure", failure_reason="no_final_max")
        return report
    clock = _timing_evidence(output_dir)
    if clock is None:
        report.update(outcome="failure", failure_reason="error")
        return report
    seconds, proof = clock
    report.update(outcome="success", output_path=artifact, seconds=seconds)
    # The runner attestation carries the sealed clock proof into the
    # index-bound receipt; the timing file digest is fixed here at execution.
    report.update(proof)
    return report


def posthoc(root, arm, scorer, scorer_sha):
    """Score a terminal successful arm with a source-frozen external scorer."""
    result = sched.posthoc_score(root, arm, scorer, scorer_sha)
    path, digest = sched.write_results(root, arm, result)
    Path(str(path) + ".sha256").write_text(digest + "\n")
    return path, digest


def extract_diagnostics(root, arm, output_dir, *, fastq_sha256,
                        exact_report=None):
    """Measure final-MAX diagnostics before any scratch can be reclaimed."""
    return px_metrics.record(root, arm, output_dir,
                             fastq_sha256=fastq_sha256,
                             exact_report=exact_report)


def _exact_report(output_dir, case, receipt):
    """Generate an exact-coverage report or fail closed with the reason."""
    from . import exact_cache, px_metrics

    _verify_case_binding(receipt, case)
    report_path = Path(output_dir) / "exact_coverage.json"
    if report_path.is_file():
        return json.loads(report_path.read_bytes())
    artifact = px_metrics.final_max(output_dir)
    if artifact is None:
        return {"status": "unavailable",
                "unavailable_reason": "no final MAX consensus sequence"}
    try:
        from benchmarks.produce_exact_coverage import generate, longest_max_conseq
        from .px_exact_source import calculator
    except ImportError as exc:
        return {"status": "unavailable",
                "unavailable_reason": f"exact coverage module unavailable: {exc}"}
    try:
        longest_max_conseq(artifact)
    except ValueError:
        return {"status": "unavailable",
                "unavailable_reason": "no final MAX consensus sequence"}
    csv_path = Path(output_dir) / "exact_coverage.csv"
    temp = Path(output_dir) / ".exact_coverage.csv.partial"
    try:
        report = generate(case.r1, case.r2, artifact, temp, overlap_size=70,
                          calculate=calculator())
    except ImportError as exc:
        temp.unlink(missing_ok=True)
        return {"status": "unavailable",
                "unavailable_reason": f"exact coverage module unavailable: {exc}"}
    try:
        hashes = _verify_case_binding(receipt, case)
        temp.replace(csv_path)
        report.update({
            "method": px_metrics.METHOD,
            "source_conseq_sha256": receipt["output_sha256"],
            "source_image_sha256": arm_image(receipt),
            "source_fastq_sha256": [hashes["R1"], hashes["R2"]],
            "micall_exact_coverage_module_sha256": exact_cache.SOURCE_SHA256,
            "exact_coverage_sha256": sched.sha256_file(csv_path),
            "exact_coverage_csv": str(csv_path),
        })
        report_path.write_text(json.dumps(report, sort_keys=True) + "\n")
        return report
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def arm_image(receipt):
    value = receipt.get("image_sha256")
    if not isinstance(value, str) or not sched.SHA256.fullmatch(value):
        raise ValueError("receipt missing image sha256")
    return value


def _verify_scoring_input(output_dir, receipt):
    """Prove the exact table the canonical scorer will open before scoring."""
    from benchmarks.compressed_tables import find_table
    root = Path(output_dir)
    artifact = find_table(root / sched.MAX_ARTIFACT,
                          root / "scratch" / sched.MAX_ARTIFACT)
    # PX keeps final MAX plain and hash-bound, even when other CSVs compress.
    # Never score a compressed shadow table or a symlink instead of that file.
    if (artifact is None or not artifact.is_file() or artifact.is_symlink()
            or sched.sha256_file(artifact) != receipt["output_sha256"]):
        raise ValueError("final MAX output is missing or changed since receipt")
    return artifact


def _bound_posthoc(root, arm, case, receipt, output_dir, scorer, scorer_sha):
    _verify_scoring_input(output_dir, receipt)
    result = sched.posthoc_score(root, arm, scorer, scorer_sha,
                                 output_dir=output_dir, case=case)
    # A concurrent replacement must not publish a score for changed bytes.
    _verify_scoring_input(output_dir, receipt)
    if sched.verify_receipt(root, arm) != receipt:
        raise ValueError("terminal receipt changed during scoring")
    return result


def posthoc_extract_and_retain(root, arm, case, receipt, *, scorer=None,
                               scorer_sha=None):
    """Seal posthoc measurements; the supervisor retires with teardown proof."""
    _verify_case_binding(arm, case)
    output_dir = Path(root) / "outputs" / (arm["tool_id"] + "-" + arm["alias"])
    if scorer is None:
        from .px_posthoc import build_default_scorer
        scorer = build_default_scorer()
        scorer_sha = scorer.source_sha256
    if scorer_sha is None:
        raise ValueError("posthoc scorer SHA-256 is required")
    result = _bound_posthoc(root, arm, case, receipt, output_dir,
                            scorer, scorer_sha)
    path, digest = sched.write_results(root, arm, result)
    Path(str(path) + ".sha256").write_text(digest + "\n")
    exact = _exact_report(output_dir, case, receipt)
    hashes = _verify_case_binding(arm, case)
    px_metrics.record(root, arm, output_dir,
                      fastq_sha256=[hashes["R1"], hashes["R2"]],
                      exact_report=exact)


def reconcile_terminal(root, registry, source, *, scorer=None, scorer_sha=None,
                       aliases=None):
    """Posthoc-reconcile terminal receipts without launching any benchmark.

    Existing successful arms get scoring, diagnostics and resource evidence
    from their retained output. Failed receipts (including infrastructure
    stops like R003) are left untouched except for a resource record carrying
    their observed peak RSS, which may be null.
    """
    sched.build_plan(registry, source, root)  # fails closed on drifted registry
    wanted = set(aliases) if aliases is not None else None
    reconciled, failures = [], []
    for identifier in sched._load_index(root):
        parsed = sched.arm_from_receipt(root, identifier)
        if parsed is None:
            continue
        if wanted is not None and parsed["alias"] not in wanted:
            continue
        receipt = sched.verify_receipt(root, parsed)
        case = source.case(parsed["cohort"], parsed["alias"])
        _verify_case_binding(parsed, case)
        _reconcile_arm(root, parsed, case, receipt, active=None,
                       active_sha=None, scorer=scorer, scorer_sha=scorer_sha,
                       reconciled=reconciled, failures=failures)
    return {"schema": "ivanka.px.reconcile.v1", "reconciled": reconciled,
            "failures_preserved": failures}


def _reconcile_arm(root, parsed, case, receipt, *, active, active_sha,
                   scorer, scorer_sha, reconciled, failures):
    from .px_posthoc import build_default_scorer

    sched.write_resource(root, parsed, receipt)
    if receipt["outcome"] != "success":
        failures.append({"alias": parsed["alias"], "cohort": parsed["cohort"],
                         "reason": receipt["failure_reason"]})
        return
    output = Path(root) / "outputs" / (
        parsed["tool_id"] + "-" + parsed["alias"])
    if active is None:
        active = scorer or build_default_scorer()
        active_sha = scorer_sha or active.source_sha256
    result = _bound_posthoc(root, parsed, case, receipt, output,
                            active, active_sha)
    path, digest = sched.write_results(root, parsed, result)
    Path(str(path) + ".sha256").write_text(digest + "\n")
    exact = _exact_report(output, case, receipt)
    hashes = _verify_case_binding(parsed, case)
    px_metrics.record(root, parsed, output,
                      fastq_sha256=[hashes["R1"], hashes["R2"]],
                      exact_report=exact)
    reconciled.append({"alias": parsed["alias"], "cohort": parsed["cohort"],
                       "result_sha256": digest})


def retention_plan(root, arms, allocated=None):
    """Plan evidence retention from verified receipts without deleting anything
    or applying a project-specific storage ceiling."""
    return px_retention.plan(root, arms, allocated)


def apply_retention(root, decision):
    """Reclaim only verified scratch from an in-budget retention plan."""
    return px_retention.apply(root, decision)


def cleanup_disposable(root, scratch, arm, result_path=None):
    """Remove disposable artifacts only after full diagnostics verification."""
    receipt = sched.verify_receipt(root, arm)
    if receipt is None:
        raise ValueError("scratch cleanup requires a verified terminal receipt")
    if result_path is not None:
        sidecar = Path(str(result_path) + ".sha256")
        if (not sidecar.is_file()
                or sidecar.read_text().strip() != sched.sha256_file(result_path)):
            raise ValueError("result hash not yet attested before cleanup")
    target = Path(scratch)
    return px_retention.reclaim_one(root, arm, target=target)


class SupervisedRunner:
    """Runner adapter for ``px_supervisor.BackgroundSupervisor``."""

    def __init__(self, registry, baseline, operate, root,
                 reserve_bytes=RESERVE_BYTES, image_resolver=None):
        self.registry, self.baseline, self.operate = registry, baseline, operate
        self.root, self.reserve_bytes = Path(root), reserve_bytes
        self.image_resolver = image_resolver

    def __call__(self, arm, case, reserve_bytes=None, *, parallel_request=None):
        output = self.root / "outputs" / (arm["tool_id"] + "-" + arm["alias"])
        output.mkdir(parents=True, exist_ok=True)
        reserve = self.reserve_bytes if reserve_bytes is None else reserve_bytes
        return run_guarded(self.registry, self.baseline, arm, case, output,
                           self.operate, reserve,
                           image_resolver=self.image_resolver,
                           parallel_request=parallel_request)


def checked_baseline(root, registry):
    """Require the actual immutable PX disk baseline before any worker arms."""
    target = Path(root).resolve() / "budget-baseline.json"
    if not target.is_file():
        return None
    if sched.sha256_file(target) != registry.get("storage_baseline_sha256"):
        return None
    data = json.loads(target.read_bytes())
    if (data.get("schema") != "ivanka.exploratory.storage-baseline.v1"
            or data.get("root") != str(Path(root).resolve())
            or data.get("image_store") != registry["policy"]["dedicated_image_store_root"]
            or data.get("workspace") != "/workspace"
            or data.get("active_job") is not None
            or data.get("frozen_manifest_sha256")
            != registry["policy"]["frozen_seven_manifest_sha256"]):
        return None
    return target


def main():
    """Inert CLI: only plan runs; supervise needs an explicit signed handoff."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--supervise", action="store_true")
    parser.add_argument("--reconcile", action="store_true",
                        help="posthoc-reconcile terminal receipts without launching")
    parser.add_argument("--alias", action="append", dest="aliases",
                        help="limit reconciliation to these public aliases")
    parser.add_argument("--armed", action="store_true")
    parser.add_argument("--parallel", action="store_true",
                        help="explicitly opt into provisioned shared resource budget")
    parser.add_argument("--check-ready", action="store_true",
                        help="exit 0 only when certified tools and handoffs exist")
    parser.add_argument("--check-admission", action="store_true",
                        help="with --check-ready, also require current disk reserve")
    parser.add_argument("--audit-temp", action="store_true",
                        help="audit stale job temporaries at cohort end; no deletion")
    parser.add_argument("--apply-temp", action="store_true",
                        help="reclaim verified stale job temporaries (requires --armed)")
    parser.add_argument("--remap-grant", type=Path,
                        help="explicit bounded coordinator grant for remap arms")
    args = parser.parse_args()
    if args.audit_temp:
        if args.apply_temp and not args.armed:
            parser.error("--apply-temp requires --armed after the single-worker boundary")
        print(json.dumps(job_temp.audit_terminal_temp(args.root,
                                                      apply=args.apply_temp),
                         sort_keys=True))
        return 0
    if args.check_admission and not args.check_ready:
        parser.error("--check-admission requires --check-ready")
    if args.check_ready:
        if args.parallel:
            from fail_closed_guard import resource_pool
            from fail_closed_guard.errors import GuardExceeded
            try:
                budget, _ = resource_pool.read_budget(args.root)
                if not budget.background_slots:
                    return 1
                from .exploratory_runtime.pilot import RAM_LIMIT
                if budget.arm_memory_bytes != RAM_LIMIT:
                    return 1
            except (OSError, ValueError, GuardExceeded):
                return 1
        data = exploratory_policy.checked(args.registry)
        baseline = checked_baseline(args.root, data)
        if baseline is None:
            return 1
        if args.check_admission:
            try:
                sched.admit_arm(args.registry, json.loads(baseline.read_bytes()),
                                args.root, RESERVE_BYTES)
            except (OSError, ValueError):
                return 1
        tools = [name for name in exploratory_policy.EXPERIMENTAL
                 if exploratory_policy.eligible(data, name)]
        # The s6 service calls this before start(). Require at least one
        # independently runnable option, not every certified tool: a partial
        # handoff or a newly enabled remap grant must not stop peers.
        runnable = [name for name in tools
                    if sup.verify_handoff(args.root, args.registry, name)]
        remap_grant = args.remap_grant or (args.root / "remap-grant.json")
        remap_ready = px_remap_dispatch.RemapDispatch(
            args.root, grant_path=remap_grant).ready()
        if not runnable and not remap_ready:
            return 1
        print(json.dumps({"ready": runnable, "remap_ready": remap_ready},
                         sort_keys=True))
        return 0
    modes = sum(bool(item) for item in (args.plan, args.supervise, args.reconcile))
    if modes != 1:
        parser.error("choose exactly one of --plan, --supervise or --reconcile")
    if args.supervise and not args.armed:
        parser.error("supervise requires --armed after image-agent handoff")
    source = load_cohort()
    if args.reconcile:
        result = reconcile_terminal(args.root, args.registry, source,
                                    aliases=args.aliases)
        print(json.dumps(result, sort_keys=True))
        return
    if args.plan:
        plan = sched.build_plan(args.registry, source, args.root)
        print(json.dumps({"tools": plan["tools"], "total": plan["total_arms"],
                          "pending": plan["pending_arms"]}, sort_keys=True))
        return
    # BackgroundSupervisor.start is the authoritative fresh plan/handoff
    # check. Hashing the entire cohort here as well adds no new protection.
    data = exploratory_policy.checked(args.registry)
    baseline = checked_baseline(args.root, data)
    if baseline is None:
        raise ValueError("missing or changed PX storage baseline")
    storage_conf = Path(data["policy"]["dedicated_podman_storage_conf"])

    def bind_image(value):
        return resolve_image_id(value, storage_conf=storage_conf)

    runner = SupervisedRunner(args.registry, baseline, launch.operate,
                              args.root, image_resolver=bind_image)
    remap_grant = args.remap_grant or (args.root / "remap-grant.json")
    remap_runner = px_remap_dispatch.RemapDispatch(
        args.root, grant_path=remap_grant)
    supervisor = sup.BackgroundSupervisor(args.registry, baseline, source, args.root,
                                          runner, remap_runner=remap_runner,
                                          diagnostics=posthoc_extract_and_retain)
    if args.parallel:
        from .px_parallel_supervisor import start_parallel
        result = start_parallel(supervisor)
    else:
        result = supervisor.start(armed=True)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    raise SystemExit(main())

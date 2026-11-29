"""Transactional, monotone publication of current MiCall cohorts to ordinary UI."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

from .current_inputs import PANEL, PHYSICAL_MANIFEST, PROGRESS_SCHEMA
from .current_validation_v2 import V6_COHORT_SHA
from .remap_diagnostic import TOOL_ID
from .remap_runner import (IMAGE_ID, INVOCATION_SHA256,
                           SOURCE_COMMIT, digest as runner_digest)
from .current_runs import current,write
from .public_view import merge_evidence, sanitize_document
from .site_build import validate_public_site
from .workload_activity import snapshot as worker_snapshot


def frozen_date(root):
    manifest=Path(root)/"run_manifest.json"
    if not manifest.is_file():
        raise ValueError("cannot publish before the source run is frozen")
    return datetime.fromtimestamp(
        manifest.stat().st_mtime,timezone.utc).strftime("%Y-%m-%d")


HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _verified_remap_retry(prior_row, row, alias, cohort):
    """Independently verify a failed->measured diagnostic retry at publish.

    The published hash alone is not proof. Every identity must match the
    canonical cohort/alias/read/image/source pins, the previous failure
    receipt must be retained, and both readings must be finite.
    """
    evidence = (row.get("measurement_evidence") or {}).get(TOOL_ID)
    if not isinstance(evidence, dict):
        return False
    receipt = evidence.get("receipt_sha256")
    old = (prior_row.get("measurement_evidence") or {}).get(TOOL_ID)
    prior_receipt = old.get("receipt_sha256") if isinstance(old, dict) else None
    if not (isinstance(receipt, str) and HEX64.fullmatch(receipt)
            and isinstance(prior_receipt, str) and HEX64.fullmatch(prior_receipt)):
        return False
    if evidence.get("prior_failure_receipt_sha256") != prior_receipt:
        return False
    # A combined cohort publishes R-R### / S-H### aliases; canonicalize back
    # to the underlying real/synthetic case before checking any pin.
    source_alias, source_cohort = alias, cohort
    if cohort == "combined" and isinstance(alias, str):
        if alias.startswith("R-"):
            source_alias, source_cohort = alias[2:], "real"
        elif alias.startswith("S-"):
            source_alias, source_cohort = alias[2:], "synthetic"
    manifest = {"real": PHYSICAL_MANIFEST,
                "synthetic": V6_COHORT_SHA}.get(source_cohort)
    if (manifest is None
            or evidence.get("canonical_manifest_sha256") != manifest
            or evidence.get("reference_panel_sha256") != PANEL
            or evidence.get("image_sha256") != IMAGE_ID
            or evidence.get("frozen_master_commit") != SOURCE_COMMIT
            or evidence.get("invocation_sha256") != INVOCATION_SHA256):
        return False
    reads = evidence.get("read_sha256")
    if (not isinstance(reads, dict) or set(reads) != {"R1", "R2"}
            or any(not (isinstance(reads[key], str) and HEX64.fullmatch(reads[key]))
                   for key in ("R1", "R2"))):
        return False
    pair = evidence.get("paired_input_sha256")
    if not (isinstance(pair, str) and HEX64.fullmatch(pair)):
        return False
    # Bind the pair digest to these exact reads; a bare 64-hex string is not
    # evidence. The retry must use the SAME attested pair as the failed case.
    if runner_digest(reads) != pair:
        return False
    prior_reads = old.get("read_sha256") if isinstance(old, dict) else None
    if (prior_reads != reads or old.get("paired_input_sha256") != pair):
        return False
    if (evidence.get("canonical_alias") is not None
            and evidence["canonical_alias"] != source_alias):
        return False
    score = (row.get("score") or {}).get(TOOL_ID)
    seconds = (row.get("seconds") or {}).get(TOOL_ID)
    if not (type(score) in (int, float) and math.isfinite(score) and score >= 0):
        return False
    return bool(type(seconds) in (int, float) and math.isfinite(seconds)
                and 0 < seconds <= 2400)


def monotone(prior,current):
    old={run["cohort"]:run for run in prior["runs"]}
    new={run["cohort"]:run for run in current["runs"]}
    if set(old)!=set(new):
        raise ValueError("current cohort identities disappeared")
    for cohort,now in new.items():
        before=old[cohort]
        if (now["id"]!=before["id"] or now["images"]!=before["images"]
                or now["expected_sample_count"]!=before["expected_sample_count"]):
            raise ValueError("current MiCall source identity changed")
        # A live publish may never erase the diagnostic roster arm.
        old_entry = next((item for item in before.get("roster", [])
                          if item.get("id") == TOOL_ID), None)
        new_entry = next((item for item in now.get("roster", [])
                          if item.get("id") == TOOL_ID), None)
        if (TOOL_ID in before.get("tools", [])
                and (TOOL_ID not in now.get("tools", [])
                     or new_entry is None)):
            raise ValueError("live publish erased the remap roster")
        if (old_entry is not None and new_entry is not None
                and old_entry.get("status") == "measured"
                and new_entry.get("status") in ("pending", "unavailable")):
            raise ValueError("live publish reverted a measured remap arm")
        for name in now["tools"]:
            before_finished = before.get("tool_progress", {}).get(
                name, {}).get("finished", 0)
            if (now.get("tool_progress", {}).get(name, {}).get("finished", 0)
                    < before_finished):
                raise ValueError("live result count regressed")
        previous={row["alias"]:row for row in before["samples"]}
        observed={row["alias"]:row for row in now["samples"]}
        for alias,row in previous.items():
            newer=observed.get(alias)
            if newer is None:
                raise ValueError("verified case vanished")
            for tool in now["tools"]:
                old_score = row.get("score", {}).get(tool)
                if old_score is not None and newer.get("score", {}).get(
                        tool) != old_score:
                    raise ValueError("previously scored MiCall arm changed")
                old_seconds = row.get("seconds", {}).get(tool)
                if old_seconds is not None and newer.get("seconds", {}).get(
                        tool) != old_seconds:
                    raise ValueError("previously timed MiCall arm changed")
                old_failures = row.get("failures", [])
                if tool in old_failures and tool not in newer.get("failures", []):
                    if tool == TOOL_ID:
                        # A genuine diagnostic retry may replace a failed
                        # observation with a measured one without the MiCall
                        # checkpoint proof only when the generation path has
                        # verified the receipt against canonical pins and
                        # retained the prior failure receipt. No other arm
                        # gets this exception.
                        if not _verified_remap_retry(row, newer, alias, cohort):
                            raise ValueError("unverified remap retry success")
                        continue
                    proof=newer.get("recovery",{}).get(tool)
                    if (not isinstance(proof,dict)
                            or proof.get("timeout_seconds")!=3000
                            or proof.get("status")!="success"
                            or not isinstance(
                                proof.get("original_checkpoint_sha256"),str)
                            or not isinstance(
                                proof.get("retry_checkpoint_sha256"),str)):
                        raise ValueError("unverified old arm failure disappeared")


def update(site,synth,physical,data,runner,attestation,images,physical_witness,physical_attestation,*,migrate=False,include_workload=False,cohort_order=("real","synthetic"),resources=None,real_retries=None,synthetic_data=None,synthetic_runner=None):
    site=Path(site)
    when=frozen_date(synth)
    generated=current(synth,physical,data,runner,attestation,images,when,
                      physical_witness,physical_attestation,resources,real_retries,
                      synthetic_data=synthetic_data,synthetic_runner=synthetic_runner)
    # Private canonical-seven validation happens on the source artifact,
    # before the neutral public transform. Nothing below this point carries
    # project acceptance into /bench/.
    from .current_validation_v2 import check_current as check_canonical_seven
    check_canonical_seven(generated)
    # The source attestation is private evidence: scrub acceptance framing at
    # the publication boundary and bind the published digest to those bytes.
    neutral_attestation=sanitize_document(json.loads(Path(attestation).read_text()))
    attestation_bytes=(json.dumps(neutral_attestation,sort_keys=True,indent=2)+
                       "\n").encode()
    attestation_digest=hashlib.sha256(attestation_bytes).hexdigest()
    for run in generated["runs"]:
        proof=run.get("micall_fork_provenance",{})
        if proof.get("status")=="verified":
            proof["attestation_sha256"]=attestation_digest
    evidence=json.loads((site/"data/assembler-evidence.json").read_text())
    # Fail closed: the historical Ivanka-image R001 remap observation must
    # never be published as verified upstream base-image remap data.
    from .remap_legacy_archive import legacy_case, legacy_measurement
    for item in evidence.get("assemblers", []):
        if item.get("id") == TOOL_ID:
            for case in item.get("cases", []):
                if legacy_case(case):
                    raise ValueError("legacy remap R001 observation is not publishable")
    for run in generated.get("runs", []):
        for sample in run.get("samples", []):
            if legacy_measurement(sample, run.get("cohort")):
                raise ValueError("legacy remap R001 observation is not publishable")
    generated,_=merge_evidence(generated,evidence)
    if include_workload:
        generated["workload"]=worker_snapshot(synth,physical,images,
                                             order=cohort_order)
    target=site/"data/runs.json"
    old=json.loads(target.read_text())
    before=all(run.get("progress_schema")==PROGRESS_SCHEMA
               for run in old["runs"])
    old_synth = next((r for r in old["runs"]
                      if r.get("cohort") == "synthetic"), {})
    new_synth = next((r for r in generated["runs"]
                      if r.get("cohort") == "synthetic"), {})
    rollover = (migrate and old_synth.get("expected_sample_count") == 400
                and new_synth.get("expected_sample_count") == 464
                and new_synth.get("score_origin") ==
                    "micall_final_max_abundant_truths_balanced_v2"
                and new_synth.get("cohort_manifest_sha256") ==
                    "90990f6109553347d37f7754cde63398a4dce57c388f90c2ce4b648530bfdfe4")
    if rollover:
        # A source change invalidates synthetic scores, but does not erase
        # completed physical measurements or allow their replacement.
        physical_before = next(r for r in old["runs"]
                               if r.get("cohort") == "real")
        physical_new = next(r for r in generated["runs"]
                            if r.get("cohort") == "real")
        monotone({"runs":[physical_before]},
                 {"runs":[physical_new]})
    elif before:
        monotone(old,generated)
    elif not migrate:
        raise ValueError("old misleading current cohorts require explicit migration")
    elif any(r.get("progress_schema")==PROGRESS_SCHEMA for r in old["runs"]):
        raise ValueError("partially migrated current runs are unsafe")
    # Validation uses an entire identical site snapshot before touching Git.
    payload=json.dumps(generated,sort_keys=True,separators=(",",":"))
    same=(before and payload==json.dumps(
        {k:v for k,v in old.items() if k!="published_at"},
        sort_keys=True,separators=(",",":")))
    if same:
        print("CURRENT_RUNS_UNCHANGED",flush=True)
        return False
    generated["published_at"]=datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="active-bench-") as scratch:
        stage=Path(scratch)/"bench"
        shutil.copytree(site,stage)
        write(stage,generated,neutral_attestation)
        validate_public_site(stage)
        for name in ("runs.json","mapping-diagnostics.json",
                     "live-fork-attestation.json"):
            source=stage/"data"/name
            destination=site/"data"/name
            pending=destination.with_suffix(".json.pending")
            pending.write_bytes(source.read_bytes())
            pending.replace(destination)
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("site","synthetic","real","real-data","runner",
                 "attestation","images","physical-witness","physical-attestation"):
        parser.add_argument("--"+name,required=True)
    parser.add_argument("--migrate",action="store_true")
    parser.add_argument("--with-activity",action="store_true")
    parser.add_argument("--cohort-order",default="real,synthetic")
    parser.add_argument("--resources",type=Path)
    parser.add_argument("--real-retries",type=Path)
    parser.add_argument("--synthetic-data",type=Path)
    parser.add_argument("--synthetic-runner",type=Path)
    # Exact coverage is already carried inside verified case diagnostics.
    # These legacy flags are accepted so the long-running service CLI remains
    # compatible; they never add or replace a measurement.
    parser.add_argument("--exact-real",type=Path)
    parser.add_argument("--exact-synthetic",type=Path)
    args=parser.parse_args()
    images=json.loads(Path(args.images).read_text())
    update(args.site,args.synthetic,args.real,args.real_data,args.runner,
           args.attestation,images,args.physical_witness,args.physical_attestation,
           migrate=args.migrate,include_workload=args.with_activity,
           cohort_order=tuple(args.cohort_order.split(",")),
           resources=args.resources,real_retries=args.real_retries,
           synthetic_data=args.synthetic_data,
           synthetic_runner=args.synthetic_runner)


if __name__=="__main__":
    main()

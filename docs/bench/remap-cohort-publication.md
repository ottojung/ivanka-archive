# Cohort-scale remap diagnostic publication boundary

This is an additive preparation step for the reference-based MiCall remap
diagnostic (Intent 017). It has no effect on Ivanka qualification, strongest-rival
floors, PSI gates, denominators or required arms.

`assembler_bench.remap_cohort_publication.build_cohort_publication` folds the
already-attested terminal receipts of a whole cohort — or a pilot subset — into
a public Assembler Bench report. It is a pure function: it never launches a
container or MiCall, never mounts truth or a scoring panel into an assembler,
never writes published data and never edits a frozen input or gate source.

Inputs:

- `report`: a public report at `ivanka.assembler-bench.public.v1`.
- `registry`: the opt-in additive remap registry.
- `deliveries`: `{cohort: {"run_id", "receipts", "plans"}}` for `real` and/or
  `synthetic`. Receipts must be terminal (`measured`, `failed`, `unavailable`)
  and digest-valid; plans supply the independent alias/read-pair attestation.

The function rebuilds each cohort's rows from receipts, validates them, requires
the plan-derived attested input mapping (rows cannot attest themselves), folds
the rows into the report, and returns a compact artifact: the augmented report,
per-cohort case/status counts and rows digests, and a proof that the decision
view and PSI are unchanged. Redelivering identical rows is a no-op. A failed or
unavailable case stays a typed non-measurement: its score and runtime are null
and de-novo-only metrics remain null with explicit unavailability reasons.

Any public write remains a separate, explicitly authorized operator decision.
The returned artifact carries `qualification_claim: NONE`, `executed_here: false`
and `published_here: false`; ten additional assemblers remain outside all
qualification decisions.

Hermetic validation:

```sh
PYTHONPATH=.:benchmarks python3 -m pytest -q benchmarks/test_remap_cohort_publication.py
```

## Canonical receipt publication (operator-gated)

`assembler_bench.remap_cohort_publication` also provides a read-only receipt
route used by the neutral publisher only after `current_publish`:

```sh
PYTHONPATH=.:benchmarks python3 -m assembler_bench.remap_cohort_publication \
  --site <staged-site-copy> --root <read-only-px-root> \
  --registry <coordinator-publication-registry>
```

It reads only `<root>/remap/receipts/<alias>.json` and the matching
`<root>/remap/attempts/*/plan.json`, groups them by run identity and cohort,
requires the registry to bind the exact frozen upstream base and scoring panel
with no Intent 018 space gate, folds them through `build_cohort_publication`,
enforces `current_publish.monotone`, validates a staged site with
`site_build.validate_public_site`, and writes `runs.json` through a `.pending`
atomic replace. Canonical receipts are never rewritten. The service invokes it
only when the coordinator supplies `REMAP_PUBLICATION_REGISTRY`; it never
installs a registry itself.

### Two different registries must not be confused

- The **scheduling registry** (`inputs.real=4478ed22…`, `cf0c5744…`) describes
  the 662-arm private scheduling manifest. It is not a publication registry:
  its cohort manifest does not match a genuine one-case receipt, so the
  publication route refuses it with `different cohort manifest`.
- The **publication registry** binds the exact one-case manifest of the
  receipt being published (`inputs.real=0458bf5e…` for R001), the frozen base
  image `e48989b9…`/`d161883f…`, panel `018f6ab2…`, `acceptance_effect: none`
  and no space gate.

Likewise, the 662-arm `d976ce0a…` file is a **scheduling manifest**, not the
frozen physical scoring panel. A coordinator grant must name the real scoring
panel file (`panel_sha256=018f6ab2…`); `RemapDispatch._grant` rejects any other
pin before reading the panel or spawning anything.

### Stub-only pre-spawn proof and invariance readback

`benchmarks/test_remap_pre_spawn_proof.py` proves the corrected R002 grant
shape without launching MiCall. The `execute` collaborator of
`execute_report` is a recording stub, so no container, lease, receipt or
score is produced. The exact coordinator artifacts are verified byte-for-byte
before the proof is emitted:

```sh
PYTHONPATH=.:benchmarks python3 -m benchmarks.test_remap_pre_spawn_proof
```

It asserts the grant template (`d9c3b1c1…`, `expires_at_utc: 0`,
`acceptance_effect: none`), the frozen scoring panel (`018f6ab2…`) and the
scheduling manifest (`d976ce0a…`). Digest equality at `execute_report`
pre-spawn admits exactly one stub call with the frozen panel; the scheduling
manifest instead fails closed with `panel_digest_drift` before the stub, and a
zero-expiry grant fails closed with `remap grant expired`. The emitted record
carries `real_execution: false` and `launches: 0`.

`benchmarks/test_remap_invariance_readback.py` compares the report with remap
rows absent, measured and failed. The qualification view digest and the full
PSI certificate are identical in all three states; failed rows carry null
scores and null de-novo-only metrics. Its staged-site test invokes the
publication route **once** for a physical and a synthetic canonical receipt
together and checks that both cohorts appear with unchanged evidence bytes.
Neither proof writes to a live site, receipt root or grant.

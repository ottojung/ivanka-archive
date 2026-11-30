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

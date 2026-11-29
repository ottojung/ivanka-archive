#!/usr/bin/env python3
"""PREPARED ONLY — preregistered PCR-jackpot final-MAX wrapper template.

Do not run without the P1 owner's named grant and a verified cap24 candidate
portable plan. Reuses the signed 9b642fb3 runtime and FIjQL's bounded pilot
runner; no new framework, no available-space query, no truth at assembly.
"""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RT = Path('/workspace/ivanka-p1-intent018-max-pr618')
# Exact-tree pins from signed 9b642fb3, NOT from the drifted working tree.
EXPECTED = {
    'benchmarks/expanded/p1_bounded_pilot_runner.py': 'de8096b4f270c943e4c9222f89708ca1e566d85bd3c03c8754909ec9fd373215',
    'benchmarks/expanded/p1_portable_build_admission.py': '543f4265c59dbe740f6853045815352c2e515b2efd1a5ab66a51d060e22198c1',
    'benchmarks/expanded/p1_full464_controller.py': '80c198dd222e07b0f8cfa91b89a1c084a40b78d75444040101b3010cf7da8a96',
    'benchmarks/expanded/p1_watchdog_readiness.py': '6be5aa47d0751344c3ef908f1c283fe880b30e536403e19ba23fa0a032d9d46f',
    'benchmarks/expanded/p1_pilot_portable_image_manifest.json': 'cda9e1a836f789c257e8480651681dcefa3ea2105e609bef2e8de41d98c71cc0',
}
HEAD = '96473fdbc5a7df6a36b87ca105d50cdc09c1e90f'  # signed cap24 candidate
CASES = (
    'pcr_jackpot-s001', 'pcr_jackpot-s002', 'pcr_jackpot-s003',
    'pcr_jackpot-s004', 'pcr_jackpot-s012', 'pcr_jackpot-s015',
    'clonal-s000', 'discordant-s000', 'minority_30pct-s000',
)
# Physical controls are selected in manifest order by a rule recorded in the
# receipt before any arm; the runner's pinned physical spec is not modified.
CASES_MANIFEST_SHA256 = None      # set from the exact preregistered manifest
PORTABLE_PLAN = None              # path to the cap24 candidate portable plan
PORTABLE_PLAN_SHA256 = None       # exact SHA256 recorded before admission


def sha(path):
    return hashlib.file_digest(open(path, 'rb'), 'sha256').hexdigest()


def verify_runtime():
    for rel, expected in EXPECTED.items():
        p = RT / rel
        if not p.is_file() or sha(p) != expected:
            raise SystemExit(f'runtime pin drift: {rel}')


def build_wrapper():
    verify_runtime()
    if not all((CASES_MANIFEST_SHA256, PORTABLE_PLAN, PORTABLE_PLAN_SHA256)):
        raise SystemExit('preregistration incomplete: cap24 pins not recorded')
    sys.path.insert(0, str(RT))
    sys.path.insert(0, str(RT / 'benchmarks'))
    from benchmarks.expanded import p1_bounded_pilot_runner as r

    r.SOURCE_COMMIT = HEAD
    r.CASES_MANIFEST = HERE / 'pcr_finalmax_cases_manifest.json'
    r.PINS_V2 = dict(r.PINS_V2)
    r.PINS_V2['cases_manifest'] = CASES_MANIFEST_SHA256
    r.PORTABLE_PLAN = Path(PORTABLE_PLAN)
    r.PORTABLE_PLAN_SHA256 = PORTABLE_PLAN_SHA256

    original = r.explicit_cases

    def explicit_cases(manifest):
        missing = [c for c in CASES if c not in manifest['cases']]
        if missing:
            raise ValueError(f'missing preregistered cases: {missing}')
        return original(manifest)

    r.explicit_cases = explicit_cases
    return r


if __name__ == '__main__':
    raise SystemExit('PREPARED ONLY: obtain named P1 grant and complete pins before running')

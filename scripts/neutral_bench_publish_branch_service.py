#!/usr/bin/env python3
"""Run the neutral publisher's data-branch mode in a fresh owned staging directory.

The existing publisher retains its lock, benchmark reads and registry ordering.
This supervisor owns only the temporary staging directory for one cycle.
The production service must be explicitly switched after live preflight.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import time


def cycle(script, parent):
    script = Path(script).resolve(strict=True)
    parent = Path(parent).resolve(strict=True)
    if "IVANKA_DATA_BRANCH_STAGE_PROTOCOL=v1" not in script.read_text():
        raise ValueError("publisher script lacks the data branch staging protocol")
    with tempfile.TemporaryDirectory(prefix="ivanka-data-branch-stage-", dir=parent) as staging:
        env = dict(os.environ, IVANKA_BRANCH_STAGE_ROOT=staging)
        return subprocess.run(["sh", str(script)], env=env, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", required=True, type=Path)
    parser.add_argument("--stage-parent", required=True, type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    while True:
        result = cycle(args.script, args.stage_parent)
        if args.once:
            raise SystemExit(result)
        time.sleep(300)


if __name__ == "__main__":
    main()

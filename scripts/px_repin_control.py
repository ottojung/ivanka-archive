#!/usr/bin/env python3
"""Derive control identity hashes from a staged checkout, never deploy it."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

REL = Path("benchmarks/assembler_bench")
GUARD = REL / "px_guard_source.py"
CONTROL = REL / "px_control_identity.json"
GUARD_ID = REL / "px_guard_identity.json"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def exact_file(root, relative):
    path = root / relative
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing or symbolic source: " + str(relative))
    return path.read_bytes()


def change_constant(text, key, value):
    pattern = rf'^{key} = "[a-f0-9]{{64}}"$'
    result, count = re.subn(pattern, f'{key} = "{value}"', text,
                            count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("missing exact constant: " + key)
    return result


def repin(root):
    """Repin only the control manifest; require unchanged guard source bytes.

    Use after a reviewed scheduler/control-only change. For a new guard
    deployment, its separate source manifest must first be generated and
    reviewed; this helper refuses to bless a guard mismatch.
    """
    root = Path(root).resolve()
    identity = json.loads(exact_file(root, CONTROL))
    guard_bytes = exact_file(root, GUARD_ID)
    text = exact_file(root, GUARD).decode()
    pin = re.search(r'^IDENTITY_SHA256 = "([a-f0-9]{64})"$', text, re.MULTILINE)
    if pin is None or digest(guard_bytes) != pin.group(1):
        raise ValueError("guard deployment manifest changed")
    guard = json.loads(guard_bytes)
    for relative, expected in guard["sources"].items():
        if digest(exact_file(root, relative)) != expected:
            raise ValueError("guard deployment source changed: " + relative)
    for relative in identity["sources"]:
        identity["sources"][relative] = digest(exact_file(root, relative))
    serialized = (json.dumps(identity, indent=2, sort_keys=True) + "\n").encode()
    text = change_constant(text, "CONTROL_IDENTITY_SHA256", digest(serialized))
    text = change_constant(text, "CONTROL_RETRY_SHA256",
                           identity["sources"][str(REL / "px_retry_authorization.py")])
    text = change_constant(text, "CONTROL_GUARD_SOURCE_SHA256", "0" * 64)
    text = change_constant(text, "CONTROL_GUARD_SOURCE_SHA256", digest(text.encode()))
    (root / CONTROL).write_bytes(serialized)
    (root / GUARD).write_text(text)
    return digest(serialized)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    root = args.checkout.resolve()
    if str(root) == "/workspace/ivanka-px-control-cutover":
        parser.error("refuse live control checkout; use a staged worktree")
    subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                   check=True, capture_output=True)
    print(repin(root))


if __name__ == "__main__":
    main()

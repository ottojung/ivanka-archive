import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("repin", ROOT / "scripts/px_repin_control.py")
repin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repin)


class ControlRepinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / repin.REL).mkdir(parents=True)
        self.retry = repin.REL / "px_retry_authorization.py"
        self.source = repin.REL / "px_cohort_scheduler.py"
        self.guard = repin.REL / "exploratory_space.py"
        for p, b in [(self.retry,b"retry"),(self.source,b"source"),(self.guard,b"guard")]:
            (self.root / p).write_bytes(b)
        (self.root / repin.GUARD_ID).write_text(json.dumps(
            {"sources": {str(self.guard): repin.digest(b"guard")}}))
        (self.root / repin.CONTROL).write_text(json.dumps(
            {"sources": {str(self.retry): "0"*64, str(self.source): "0"*64}}))
        (self.root / repin.GUARD).write_text(
            "".join(f'{k} = "{ "0"*64 }"\n' for k in (
                "CONTROL_IDENTITY_SHA256","CONTROL_RETRY_SHA256","CONTROL_GUARD_SOURCE_SHA256"))
            + f'IDENTITY_SHA256 = "{repin.digest((self.root / repin.GUARD_ID).read_bytes())}"\n')

    def test_deterministic_and_changes_only_control(self):
        first = repin.repin(self.root)
        manifest = json.loads((self.root/repin.CONTROL).read_bytes())
        self.assertEqual(manifest["sources"][str(self.source)], repin.digest(b"source"))
        self.assertEqual(first, repin.repin(self.root))
        text = (self.root/repin.GUARD).read_text()
        values = dict(line.split(" = ") for line in text.splitlines())
        self.assertEqual(json.loads(values["CONTROL_IDENTITY_SHA256"]), first)
        canonical = repin.change_constant(text, "CONTROL_GUARD_SOURCE_SHA256", "0"*64)
        self.assertEqual(json.loads(values["CONTROL_GUARD_SOURCE_SHA256"]),
                         hashlib.sha256(canonical.encode()).hexdigest())

    def test_refuses_guard_drift(self):
        before = (self.root/repin.CONTROL).read_bytes()
        (self.root/self.guard).write_bytes(b"changed guard")
        with self.assertRaisesRegex(ValueError, "guard deployment source changed"):
            repin.repin(self.root)
        self.assertEqual((self.root/repin.CONTROL).read_bytes(), before)

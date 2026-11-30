"""Hermetic receipt plumbing tests for the local candidate_plan delta.

The private two-candidate portable plan is used ONLY for row/label lookup;
the copy-overlay build plan remains the immutable build input. No image,
container, podman store, shared lease/watchdog or live evidence is touched.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from expanded import p1_bounded_pilot_runner as runner
from expanded import p1_portable_build_admission as admission
from fail_closed_guard import copy_overlay

SOURCE_BUILD = "a" * 64
SOURCE_CANDIDATE = "b" * 40
IMAGE = "sha256:" + "e" * 64


def make_row(root, name, commit, role):
    portable = root / f"{name}-portable"
    native = root / f"{name}-native"
    portable.write_bytes(("portable-" + name).encode())
    native.write_bytes(("native-" + name).encode())
    return {
        "source_commit": commit,
        "role": role,
        "portable_binary_sha256": runner.sha256(portable),
        "native_binary_sha256": runner.sha256(native),
        "portable_binary_path": str(portable),
        "native_binary_path": str(native),
    }


class CandidatePlanReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.build_row = make_row(self.root, "build", SOURCE_BUILD, "copy-plan-role")
        self.candidate_row = make_row(self.root, "candidate", SOURCE_CANDIDATE, "private-period-role")
        self.build_plan = {"schema": copy_overlay.SCHEMA, "candidates": [self.build_row]}
        self.candidate_plan = {
            "schema": "ivanka.p1.portable-artifact-plan.v1",
            "candidates": [self.build_row, self.candidate_row],
        }
        self.plan_path = self.root / "candidate-plan.json"
        self.plan_path.write_text(json.dumps(self.candidate_plan, sort_keys=True) + "\n")
        self.namespace = self.root / "receipt-ns"
        self.namespace.mkdir()
        self.result = self.namespace / "copy-overlay-result.json"
        self.result.write_text(json.dumps({"tool": "copy_overlay", "status": "completed"}) + "\n")
        self.verified_calls = []

    def fake_verify_portable_plan(self, doc):
        self.assertEqual(doc, self.candidate_plan)
        return doc

    def fake_verify_result(self, path, *, expected_sha, expected_plan_sha,
                           expected_image, expected_labels, root=None):
        target = Path(path)
        actual = runner.sha256(target)
        if actual != expected_sha:
            raise ValueError("copy_overlay result pin mismatch")
        self.assertEqual(expected_plan_sha, copy_overlay.plan_digest(self.build_plan))
        self.assertEqual(expected_image, IMAGE.removeprefix("sha256:"))
        self.assertEqual(expected_labels,
                         runner.expected_portable_labels(self.candidate_row))
        self.verified_calls.append((str(target), actual))
        return {"validated": True, "sha256": actual}

    def write(self, *, candidate_plan):
        with mock.patch.object(admission.runner, "verify_portable_plan",
                               side_effect=self.fake_verify_portable_plan), \
             mock.patch.object(admission.runner, "verify_copy_overlay_result",
                               side_effect=self.fake_verify_result):
            return admission.write_receipt(
                self.namespace, plan=self.build_plan, result=self.result,
                image_digest=IMAGE, operator_confirm="owner-x", verify=True,
                source_commit=SOURCE_CANDIDATE, candidate_plan=candidate_plan)

    def test_candidate_plan_path_selects_private_row_and_binds_result(self):
        made = self.write(candidate_plan=str(self.plan_path))
        doc = made["doc"]
        self.assertEqual(doc["source_commit"], SOURCE_CANDIDATE)
        self.assertEqual(doc["role"] if "role" in doc else
                         self.candidate_row["role"], self.candidate_row["role"])
        self.assertEqual(doc["portable_binary_sha256"],
                         self.candidate_row["portable_binary_sha256"])
        self.assertEqual(doc["native_binary_sha256"],
                         self.candidate_row["native_binary_sha256"])
        self.assertEqual(doc["copy_overlay_result"]["path"], str(self.result))
        self.assertEqual(doc["copy_overlay_result"]["sha256"], runner.sha256(self.result))
        self.assertEqual(made["sha256"], runner.sha256(made["path"]))
        self.assertEqual(len(self.verified_calls), 1)

    def test_candidate_plan_object_and_cli_flag(self):
        made = self.write(candidate_plan=self.candidate_plan)
        self.assertEqual(made["doc"]["source_commit"], SOURCE_CANDIDATE)
        argv = ["receipt", "--plan", "plan.json", "--result", "result.json",
                "--image", IMAGE, "--out", str(self.namespace),
                "--operator-confirm", "owner-x",
                "--source-commit", SOURCE_CANDIDATE,
                "--candidate-plan", str(self.plan_path)]
        with mock.patch.object(admission, "write_receipt",
                               return_value={"path": Path("r"), "sha256": "s"}) as w, \
             mock.patch.object(Path, "read_text", return_value="{}"), \
             mock.patch("sys.stdout"):
            admission.main(argv)
        self.assertEqual(w.call_args.kwargs["candidate_plan"], str(self.plan_path))

    def test_immutable_result_validation_and_no_overwrite(self):
        made = self.write(candidate_plan=str(self.plan_path))
        receipt_path, receipt_sha = made["path"], made["sha256"]
        seen = {}

        def verify_receipt(path, *, expected_sha, plan=None, root=None):
            self.assertEqual(runner.sha256(path), expected_sha)
            doc = json.loads(Path(path).read_text())
            ref = doc["copy_overlay_result"]
            if runner.sha256(ref["path"]) != ref["sha256"]:
                raise ValueError("copy_overlay result mutated after receipt")
            rows = [row for row in plan["candidates"]
                    if row["source_commit"] == doc["source_commit"]]
            if len(rows) != 1:
                raise ValueError("receipt candidate not unique")
            seen["source_commit"] = doc["source_commit"]
            return {"validated": True}

        with mock.patch.object(admission.runner,
                               "verify_portable_postbuild_receipt",
                               side_effect=verify_receipt):
            validated = admission.verify_receipt(
                receipt_path, sha256=receipt_sha, plan=self.candidate_plan,
                root=self.root)
            self.assertTrue(validated["validated"])
            self.assertEqual(seen["source_commit"], SOURCE_CANDIDATE)
            # Mutating the result bytes after receipt must fail closed.
            self.result.write_text('{"tool":"copy_overlay","status":"completed","mutated":true}\n')
            with self.assertRaises(ValueError) as caught:
                admission.verify_receipt(
                    receipt_path, sha256=receipt_sha, plan=self.candidate_plan,
                    root=self.root)
            self.assertIn("mutated", str(caught.exception))
        with mock.patch.object(admission.runner, "verify_portable_plan",
                               side_effect=self.fake_verify_portable_plan), \
             mock.patch.object(admission.runner, "verify_copy_overlay_result",
                               side_effect=self.fake_verify_result):
            with self.assertRaises(ValueError):
                self.write(candidate_plan=str(self.plan_path))


if __name__ == "__main__":
    unittest.main()

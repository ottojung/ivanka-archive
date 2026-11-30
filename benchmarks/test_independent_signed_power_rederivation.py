"""Synthetic checks for the first-principles signed-power re-derivation.

Only invented signed deltas are used: no benchmark case, truth, reference,
clinical output or sample identifier is involved.
"""

import unittest
from decimal import Decimal

import independent_signed_power_rederivation as rederivation


class SignedPowerRederivationTests(unittest.TestCase):
    def test_module_is_self_contained(self):
        self.assertTrue(rederivation.self_test())

    def test_empty_and_zero_only_cohorts_fail_at_r_zero(self):
        self.assertEqual(rederivation.signed_power([])["paired"], 0)
        zero = rederivation.signed_power([0, 0])
        self.assertEqual(zero["psi0"], 0)
        self.assertFalse(zero["positive_all_nonnegative"])

    def test_tie_counts_in_denominator_but_not_numerator(self):
        proof = rederivation.signed_power([1, 0, 0])
        self.assertEqual((proof["gains"], proof["losses"], proof["ties"]),
                         (1, 0, 2))
        self.assertAlmostEqual(proof["psi0"], 1 / 3)
        self.assertTrue(proof["positive_all_nonnegative"])

    def test_moments_match_closed_form(self):
        proof = rederivation.signed_power([Decimal(3), Decimal(-1), Decimal(1)])
        self.assertAlmostEqual(proof["psi0"], 1 / 3)
        self.assertAlmostEqual(proof["psi1"], 1)
        self.assertAlmostEqual(proof["psi2"], 3)

    def test_negative_tail_and_interior_minimum(self):
        tail = rederivation.signed_power([2, 2, -3])
        self.assertEqual(tail["psi_at_positive_infinity"], "-inf")
        self.assertFalse(tail["positive_all_nonnegative"])
        interior = rederivation.signed_power([10, -4, -4, -4])
        self.assertEqual(interior["min_cumulative_net"], -2)
        self.assertFalse(interior["tail_certificate_holds"])

    def test_missing_arm_is_never_a_full_cohort_win(self):
        row = {"original_rivals": {tool: {"status": "success", "score": 1,
                                          "runtime_seconds": 1}
                                   for tool in rederivation.RIVALS}}
        arms = rederivation.rival_completeness([row, row, row], expected=4)
        self.assertTrue(all(item["identity_holds"] for item in arms.values()))
        self.assertTrue(all(not item["full_cohort_eligible"]
                            for item in arms.values()))
        self.assertTrue(all(item["missing_or_failed_total"] == 1
                            for item in arms.values()))

    def test_floor_recompute_and_report_cache(self):
        rivals = {tool: {"status": "success", "score": 100,
                         "runtime_seconds": 1} for tool in rederivation.RIVALS}
        rivals["iva"] = {"status": "success", "score": 90, "runtime_seconds": 1}
        row = {"candidate_score": 100,
               "original_best_available_rival_score": 100,
               "original_iva_score": 90, "original_rivals": rivals}
        self.assertEqual(rederivation.recomputed_floor_failures([row]),
                         {"best_available": 0, "iva": 0,
                          "reported_cache_mismatch": 0})
        row["candidate_score"] = 80
        self.assertEqual(rederivation.recomputed_floor_failures([row])["iva"], 1)


if __name__ == "__main__":
    unittest.main()

"""Fast COPY-exit teardown: quiescence proof for genuinely exited members.

Hermetic process tables only; no live worker, podman store, lease, STOP or
benchmark is touched. A successful short COPY build can be sampled while a
helper is in the kernel's transient X/x dead state with a null VmRSS. The
teardown proof must accept that exact exit (with a two-stat identity proof)
without accepting live members, positive RSS, unreadable records, reused
identity or an absent real exit status.
"""
import unittest

from fail_closed_guard import build, watchdog
from fail_closed_guard.errors import TeardownError

BOUND = {"state": "bound_group", "pid": 616317, "pgid": 616317,
         "fingerprint": [474900000, 4026532737, "build"],
         "stable": True, "mode": "copy_overlay"}


def rec(pid, state, rss, *, pgid=616317, starttime=474900001,
        exit_proven=False, ns=4026532737, unavailable=False):
    return {"pid": pid, "ppid": 616317, "pgid": pgid,
            "starttime": starttime, "pid_ns": ns, "cmdline_sha": "build",
            "state": state, "exit_proven": exit_proven, "rss": rss,
            "cgroup": "0::/", "structural_unavailable": unavailable}


class FastCopyExitQuiescenceTest(unittest.TestCase):
    def callbacks(self):
        return watchdog.group_callbacks(BOUND)

    def stop(self, table, *, natural_exit=True):
        verify, absent = self.callbacks()
        return build.stop_group_by_id(
            BOUND["pgid"], snapshot=lambda: table, sleep=lambda _: None,
            clock=lambda: 0.0, verify=verify, absent=absent,
            quiesced=lambda _pgid, t: watchdog.group_quiesced(BOUND, t),
            natural_exit=natural_exit)

    def test_x_dead_helper_with_stat_proven_exit_is_quiescent(self):
        table = {616318: rec(616318, "X", None, exit_proven=True)}
        self.assertTrue(watchdog.group_quiesced(BOUND, table))
        proof = self.stop(table)
        self.assertEqual(proof["method"], "natural_exit_quiesced")
        self.assertIs(proof["stopped"], True)
        self.assertFalse(proof["kernel_enforcement"])

    def test_lower_x_dead_helper_with_stat_proven_exit_is_quiescent(self):
        table = {616318: rec(616318, "x", None, exit_proven=True)}
        self.assertEqual(self.stop(table)["method"], "natural_exit_quiesced")

    def test_z_zombie_with_null_rss_still_quiescent(self):
        table = {616318: rec(616318, "Z", None, exit_proven=True)}
        self.assertEqual(self.stop(table)["method"], "natural_exit_quiesced")

    def test_null_rss_without_exit_proof_never_quiesces(self):
        table = {616318: rec(616318, "X", None, exit_proven=False)}
        self.assertFalse(watchdog.group_quiesced(BOUND, table))
        with self.assertRaises(TeardownError) as caught:
            self.stop(table)
        self.assertEqual(str(caught.exception), "natural_exit_unproven")

    def test_positive_rss_zombie_never_quiesces(self):
        table = {616318: rec(616318, "Z", 4096, exit_proven=True)}
        self.assertFalse(watchdog.group_quiesced(BOUND, table))
        with self.assertRaises(TeardownError):
            self.stop(table)

    def test_live_member_never_quiesces(self):
        table = {616318: rec(616318, "S", 4096)}
        self.assertFalse(watchdog.group_quiesced(BOUND, table))
        with self.assertRaises(TeardownError):
            self.stop(table)

    def test_reused_identity_or_pgid_never_quiesces(self):
        reused = {616317: rec(616317, "Z", None, starttime=999,
                              exit_proven=True)}
        self.assertFalse(watchdog.group_quiesced(BOUND, reused))
        with self.assertRaises(TeardownError):
            self.stop(reused)
        other_group = {616318: rec(616318, "X", None, pgid=999,
                                   exit_proven=True)}
        self.assertFalse(watchdog.group_quiesced(BOUND, other_group))
        # An unrelated process in another PGID with a different kernel identity
        # is safe exact absence: the bound group is gone and no PID is signalled.
        self.assertEqual(self.stop(other_group)["method"],
                         "natural_exit_absence_proven")

    def test_unreadable_record_never_quiesces(self):
        table = {616318: rec(616318, "X", None, exit_proven=True,
                             unavailable=True)}
        self.assertFalse(watchdog.group_quiesced(BOUND, table))
        with self.assertRaises(TeardownError):
            self.stop(table)

    def test_no_real_exit_status_never_claims_natural_exit(self):
        table = {616318: rec(616318, "X", None, exit_proven=True)}
        with self.assertRaises(TeardownError) as caught:
            self.stop(table, natural_exit=False)
        self.assertNotEqual(str(caught.exception), "natural_exit_unproven")

    def test_absent_group_still_absence_proven(self):
        proof = self.stop({})
        self.assertEqual(proof["method"], "natural_exit_absence_proven")


if __name__ == "__main__":
    unittest.main()

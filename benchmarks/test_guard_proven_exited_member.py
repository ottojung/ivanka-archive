"""Adversarial tests for exact non-anchor exit evidence and missing RSS."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fail_closed_guard import proc, tree, startup, watch
from fail_closed_guard.errors import GuardExceeded

CID = "a"*64
PROOF = {"cid":CID,"container_removed":True,"fresh_absence_check":True}


def record(pid, **changes):
    value = {"pid":pid,"ppid":1 if pid==100 else 100,"pgid":100,
             "starttime":pid+10,"pid_ns":55,"state":"S","rss":1024,
             "cmdline_sha":"b"*64,"cgroup":"0::/unit",
             "structural_unavailable":False,"exit_proven":False}
    value.update(changes)
    return value


class ExitedMemberTests(unittest.TestCase):
    def test_same_snapshot_exact_exited_child_and_measured_anchor(self):
        table = {100:record(100),101:record(101,rss=None,state="Z",exit_proven=True)}
        self.assertEqual(tree.rss_bytes(table,{100,101},anchor_pid=100),1024)
        for changes in (
                {"exit_proven":False},{"state":"R"},{"pid":102},
                {"starttime":None},{"pid_ns":None},{"ppid":None},
                {"structural_unavailable":True},{"stat_second_error":"identity_changed"},
                {"status_error":"PermissionError"}):
            with self.subTest(changes=changes):
                bad = dict(table)
                bad[101] = {**bad[101],**changes}
                with self.assertRaises(GuardExceeded) as caught:
                    tree.rss_bytes(bad,{100,101},anchor_pid=100)
                self.assertEqual(caught.exception.reason,"measurement_unavailable")
                self.assertEqual(caught.exception.measurement_detail["pid"],101)
        with self.assertRaises(GuardExceeded):
            tree.rss_bytes(table,{100,101})
        with self.assertRaises(GuardExceeded):
            tree.rss_bytes(table,{100,101,102},anchor_pid=100)

    def test_exited_anchor_is_not_a_zero_measurement(self):
        for rss in (None,0):
            table = {100:record(100,rss=rss,state="Z",exit_proven=True),
                     101:record(101)}
            with self.assertRaises(GuardExceeded) as caught:
                tree.rss_bytes(table,{100,101},anchor_pid=100)
            self.assertEqual(caught.exception.measurement_detail["scope"],"anchor")

    def test_real_readable_values_still_summed(self):
        table = {100:record(100,rss=100),101:record(101,rss=200)}
        self.assertEqual(tree.rss_bytes(table,{100,101},anchor_pid=100),300)
        for value in (-1,False,2.5):
            table[101]["rss"]=value
            with self.assertRaises(GuardExceeded):
                tree.rss_bytes(table,{100,101},anchor_pid=100)

    def test_proc_second_stat_proves_only_exact_same_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry=Path(tmp)/"101"
            (entry/"ns").mkdir(parents=True)
            (entry/"ns/pid").touch()
            (entry/"cmdline").write_bytes(b"worker")
            (entry/"status").write_text("State:\tZ (zombie)\n")
            (entry/"cgroup").write_text("0::/unit\n")
            first=("R",100,100,111)
            for second,expected in ((("Z",100,100,111),True),
                                    (("X",100,100,111),True),
                                    (("R",100,100,111),False),
                                    (("Z",100,100,112),False),
                                    (FileNotFoundError(),False)):
                with self.subTest(second=second), patch.object(proc,"_stat",side_effect=[first,second]):
                    r=proc._record(entry)
                    self.assertEqual(r["exit_proven"],expected)
                    self.assertIsNone(r["rss"])
                    if second == ("Z",100,100,112):
                        self.assertTrue(r["structural_unavailable"])
                        self.assertEqual(r["stat_second_error"],"identity_changed")
            (entry/"status").write_text("VmRSS: 123 kB\n")
            with patch.object(proc,"_stat",return_value=first) as stat:
                r=proc._record(entry)
                self.assertEqual(stat.call_count,1)
                self.assertEqual(r["rss"],123*1024)
                self.assertFalse(r["exit_proven"])

    def test_failed_sample_keeps_member_and_attestation_reasons(self):
        a=record(100)
        bound=startup.bind(CID,100,a)
        bad={100:a,101:record(101,rss=None,state="Z",exit_proven=False)}
        def fail_exit():
            raise GuardExceeded("identity_lost")
        with self.assertRaises(GuardExceeded) as caught:
            watch.watch_bound(bound,limit=10000,wall_seconds=10,running=lambda:True,
                              snapshot=lambda:bad,measure=lambda:None,
                              stop=lambda _:PROOF,attest_exit=fail_exit,strict_proof=True)
        self.assertEqual(caught.exception.reason,"identity_lost")
        gap=caught.exception.guard_result["sample_gap"]
        self.assertEqual(gap["trigger"],"measurement_unavailable")
        self.assertEqual(gap["measurement_detail"]["pid"],101)
        self.assertEqual(gap["unproven_missing_rss"],1)
        self.assertEqual(gap["attestation_error"],"identity_lost")
        self.assertIsNone(caught.exception.guard_result["peak_rss"])
        self.assertEqual(caught.exception.guard_result["teardown"],PROOF)

    def test_missing_live_rss_reread_requires_positive_same_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp)/"101"
            (entry/"ns").mkdir(parents=True)
            (entry/"ns/pid").touch()
            (entry/"cmdline").write_bytes(b"worker")
            (entry/"cgroup").write_text("0::/unit\n")
            first = ("R",100,100,111)
            for rss,third,expected in (
                (123*1024,first,123*1024),
                (None,first,None),(0,first,None),
                (123*1024,("R",100,100,112),None),
                (123*1024,("Z",100,100,111),None),
                (123*1024,("R",99,100,111),None),
                (123*1024,FileNotFoundError(),None)):
                with self.subTest(rss=rss,third=third), patch.object(proc,"_stat",side_effect=[first,first,third]), patch.object(proc,"_status_rss",side_effect=[None,rss]) as read:
                    r = proc._record(entry)
                    self.assertEqual(r["rss"],expected)
                    self.assertFalse(r["exit_proven"])
                    self.assertEqual(read.call_count,2)
                    if expected is None:
                        with self.assertRaises(GuardExceeded):
                            tree.rss_bytes({100:record(100),101:r},{100,101},anchor_pid=100)
                    else:
                        self.assertEqual(tree.rss_bytes({100:record(100),101:r},{100,101},anchor_pid=100),1024+expected)
            with patch.object(proc,"_stat",side_effect=[first,first]), patch.object(proc,"_status_rss",side_effect=PermissionError) as read:
                self.assertIsNone(proc._record(entry)["rss"])
                self.assertEqual(read.call_count,1)

    def test_missing_live_rss_reread_rejects_changed_namespace_or_cgroup(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp)/"101"
            (entry/"ns").mkdir(parents=True)
            (entry/"ns/pid").touch()
            (entry/"cmdline").write_bytes(b"worker")
            (entry/"cgroup").write_text("0::/unit\n")
            first = ("R",100,100,111)
            for change in ("namespace","cgroup"):
                (entry/"cgroup").write_text("0::/unit\n")
                def reread(change=change):
                    if change == "namespace":
                        (entry/"ns/pid").rename(entry/"ns/old")
                        (entry/"ns/pid").touch()
                    else:
                        (entry/"cgroup").write_text("0::/other\n")
                    return 123*1024
                reads = iter([lambda:None,reread])
                with self.subTest(change=change), patch.object(proc,"_stat",side_effect=[first,first,first]), patch.object(proc,"_status_rss",side_effect=lambda _, reads=reads:next(reads)()):
                    r = proc._record(entry)
                    self.assertIsNone(r["rss"])
                    self.assertTrue(r["structural_unavailable"])
                    self.assertEqual(r["rss_reread"],"identity_changed")

    def test_successful_receipt_counts_only_complete_verified_rereads(self):
        a=record(100)
        bound=startup.bind(CID,100,a)
        good={100:a,101:record(101,rss=2048,rss_reread="positive_same_identity"),
              102:record(102,rss=None,state="Z",exit_proven=True),
              200:record(200,pid_ns=999,ppid=1,rss_reread="positive_same_identity")}
        good2={**good,101:record(101,rss=2048)}
        tables=iter([good,good2])
        states=iter([True,True,False])
        result=watch.watch_bound(bound,limit=10000,wall_seconds=10,running=lambda:next(states),
                  snapshot=lambda:next(tables),measure=lambda:None,stop=lambda _:PROOF,
                  sleep=lambda _:None,strict_proof=True)
        self.assertEqual(result["rss_reread_observations"],{
            "complete_tree_samples":2,
            "tree_samples_with_positive_reread":1,
            "positive_reread_member_observations":1,
            "max_reread_members_in_one_sample":1})
        self.assertEqual(result["peak_rss"],3072)

        incomplete={**good,103:record(103,rss=None)}
        tables=iter([good,incomplete])
        def fail_exit():
            raise GuardExceeded("identity_lost")
        with self.assertRaises(GuardExceeded) as caught:
            watch.watch_bound(bound,limit=10000,wall_seconds=10,running=lambda:True,
                  snapshot=lambda:next(tables),measure=lambda:None,stop=lambda _:PROOF,
                  sleep=lambda _:None,strict_proof=True,attest_exit=fail_exit)
        self.assertEqual(caught.exception.guard_result["rss_reread_observations"],{
            "complete_tree_samples":1,
            "tree_samples_with_positive_reread":1,
            "positive_reread_member_observations":1,
            "max_reread_members_in_one_sample":1})

    def test_missing_rss_stat_is_diagnostic_not_exit_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "101"
            entry.mkdir()
            fields = ["0"] * 22
            fields[0], fields[1], fields[2] = "R", "100", "100"
            fields[6], fields[17], fields[19], fields[21] = "4", "1", "111", "0"
            def write_stat(pid=101):
                (entry / "stat").write_text(str(pid) + " (name) with paren) " + " ".join(fields))
            write_stat()
            obs = proc._missing_rss_stat(entry, ("R", 100, 100, 111))
            self.assertEqual(obs, {"status":"observed", "state":"R",
                                  "flags":4, "num_threads":1, "rss_pages":0})
            bad = record(101, rss=None, state="R", missing_rss_stat=obs)
            with self.assertRaises(GuardExceeded) as caught:
                tree.rss_bytes({100:record(100),101:bad}, {100,101}, anchor_pid=100)
            self.assertEqual(caught.exception.measurement_detail["missing_rss_stat"], obs)
            fields[19] = "112"
            write_stat()
            self.assertEqual(proc._missing_rss_stat(entry, ("R",100,100,111)),
                             {"status":"identity_changed"})
            fields[19] = "111"
            write_stat(pid=102)
            self.assertEqual(proc._missing_rss_stat(entry, ("R",100,100,111)),
                             {"status":"ValueError"})
            (entry / "stat").write_text("101 (broken) R")
            self.assertEqual(proc._missing_rss_stat(entry, ("R",100,100,111)),
                             {"status":"IndexError"})

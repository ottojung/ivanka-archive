"""Lossless single-fetch data branch, bounded restore, and source-only Pages."""
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from assembler_bench import branch_data, site_build

SITE = Path(__file__).resolve().parents[1] / "site" / "bench"


class BranchDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.files = {name: (json.dumps({"asset":name,"values":list(range(60))})+"\n").encode()
                      for name in branch_data.ASSETS}

    def test_deterministic_exact_roundtrip(self):
        frame = branch_data.pack(self.files)
        self.assertEqual(frame, branch_data.pack(self.files))
        self.assertEqual(branch_data.unpack(frame), self.files)
        site = self.root/"site"
        site.mkdir()
        branch_data.restore(frame,site)
        for name, value in self.files.items():
            path = site/"data"/name
            actual = (gzip.decompress(path.with_suffix(".json.gz").read_bytes())
                      if name=="runs.json" else path.read_bytes())
            self.assertEqual(actual,value)

    def test_corrupted_and_invalid_inputs_refused(self):
        with self.assertRaises(ValueError):
            branch_data.pack({})
        frame = branch_data.pack(self.files)
        raw = bytearray(gzip.decompress(frame))
        raw[-2] ^= 1
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            branch_data.unpack(gzip.compress(raw))
        with self.assertRaisesRegex(ValueError,"trailing"):
            branch_data.unpack(gzip.compress(gzip.decompress(frame)+b"x"))
        with self.assertRaises(ValueError):
            branch_data.unpack(b"")
        with patch.object(branch_data,"MAX_DECODED",16):
            with self.assertRaisesRegex(ValueError,"decoded"):
                branch_data.unpack(frame)

    def test_stage_restores_remote_without_git_data(self):
        src = self.root/"source"
        shutil.copytree(SITE,src,ignore=shutil.ignore_patterns("data"))
        dest,prior=self.root/"stage",self.root/"prior"
        branch=Mock()
        branch.tip.return_value="a"*40
        branch.read.return_value=branch_data.pack(self.files)
        with patch.object(site_build,"validate_public_site") as validate:
            branch_data.stage(branch,src,dest,prior)
            validate.assert_called_once_with(dest)
        self.assertEqual(prior.read_text().strip(),"a"*40)
        self.assertFalse((src/"data").exists())
        self.assertEqual(gzip.decompress((dest/"data/runs.json.gz").read_bytes()),self.files["runs.json"])

    def test_refuses_stale_or_unchanged_publication(self):
        repo=self.root/"repo"
        repo.mkdir()
        b=branch_data.Branch(repo)
        frame=branch_data.pack(self.files)
        with patch.object(b,"tip",return_value="a"*40), patch.object(b,"read",return_value=frame), patch.object(b,"git") as git:
            with self.assertRaisesRegex(ValueError,"advanced"):
                b.publish(frame,"b"*40)
            self.assertEqual(b.publish(frame,"a"*40),"a"*40)
            git.assert_not_called()

    def test_source_only_pages_build(self):
        src=self.root/"source"
        shutil.copytree(SITE,src,ignore=shutil.ignore_patterns("data"))
        output=self.root/"pages"
        site_build.build(output,src)
        self.assertFalse((output/"bench/data").exists())
        self.assertTrue((output/"bench/branch_data.js").is_file())

    @unittest.skipUnless(shutil.which("node"),"Node.js unavailable")
    def test_browser_one_fetch_and_integrity(self):
        frame=self.root/"frame.gz"
        frame.write_bytes(branch_data.pack(self.files))
        script=r"""
const assert=require("node:assert/strict");
const fs=require("node:fs");
const zlib=require("node:zlib");
const [modulePath,file]=process.argv.slice(1);
const reader=require(modulePath), raw=fs.readFileSync(file);
let calls=0, payload=raw;
async function request(url,opts) {
  calls++;
  assert.equal(url,"https://raw.githubusercontent.com/ottojung/ivanka/benchmark-data/snapshot.gz");
  assert.equal(opts.credentials,"omit");
  assert.equal(opts.redirect,"error");
  return new Response(payload);
}
(async()=>{
  const s=await reader.load(request);
  for(const name of ["runs.json","history.json","mapping-diagnostics.json","assembler-evidence.json","container-image-ids.json","live-fork-attestation.json","resource-policy.json"])
    assert.deepEqual(await s.get(name),{asset:name,values:Array.from({length:60},(_,i)=>i)});
  assert.equal(calls,1);
  const broken=zlib.gunzipSync(raw);
  broken[broken.length-2]^=1;
  payload=zlib.gzipSync(broken);
  const bad=await reader.load(request);
  await assert.rejects(bad.get("resource-policy.json"),/integrity failure/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        result=subprocess.run(["node","-e",script,str(SITE/"branch_data.js"),str(frame)],
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

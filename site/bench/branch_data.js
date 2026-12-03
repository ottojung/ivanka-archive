"use strict";
/* One public GitHub raw request per page load. All assets are from the same
   signed data-branch snapshot, regardless of concurrent publication. */
const BenchBranchData = (() => {
  const url = "https://raw.githubusercontent.com/ottojung/ivanka/benchmark-data/snapshot.gz";
  const schema = "ivanka.assembler-bench.branch-snapshot.v1";
  const names = ["runs.json", "history.json", "mapping-diagnostics.json",
    "assembler-evidence.json", "container-image-ids.json",
    "live-fork-attestation.json", "resource-policy.json"];
  const maxDecoded = 512 * 1024 * 1024;
  const maxCompressed = 90 * 1024 * 1024;
  const decoder = new TextDecoder("utf-8", {fatal:true});
  async function limited(stream, limit) {
    const reader=stream.getReader(), parts=[];
    let count=0;
    try {
      while(true) {
        const {done,value}=await reader.read();
        if(done)break;
        count+=value.byteLength;
        if(count>limit)throw new Error("Benchmark snapshot exceeds size limit");
        parts.push(value);
      }
    } finally {
      await reader.cancel().catch(()=>{});
      reader.releaseLock();
    }
    return new Blob(parts);
  }
  async function load(fetcher=fetch) {
    const response=await fetcher(url,{cache:"no-store",credentials:"omit",redirect:"error"});
    if(!response.ok||!response.body)throw new Error("Benchmark data HTTP "+response.status);
    const compressed=await limited(response.body,maxCompressed);
    const data=await limited(compressed.stream().pipeThrough(new DecompressionStream("gzip")),maxDecoded);
    const bytes=new Uint8Array(await data.arrayBuffer());
    const end=bytes.subarray(0,16385).indexOf(10);
    if(end<0)throw new Error("Invalid benchmark snapshot header");
    const header=JSON.parse(decoder.decode(bytes.subarray(0,end)));
    if(header.schema!==schema||!header.assets||Object.keys(header.assets).length!==names.length)
      throw new Error("Invalid benchmark snapshot schema");
    const entries=new Map();
    let offset=end+1;
    for(const name of names) {
      const entry=header.assets[name];
      if(!entry||!Number.isSafeInteger(entry.bytes)||entry.bytes<=0||
         entry.bytes>bytes.length-offset||!(/^[0-9a-f]{64}$/).test(entry.sha256))
        throw new Error("Invalid benchmark asset: "+name);
      entries.set(name,{entry,offset});
      offset+=entry.bytes;
    }
    if(offset!==bytes.length)throw new Error("Unexpected benchmark snapshot bytes");
    return {
      async get(name) {
        const item=entries.get(name);
        if(!item)throw new Error("Unknown benchmark asset");
        const view=bytes.subarray(item.offset,item.offset+item.entry.bytes);
        const hash=new Uint8Array(await crypto.subtle.digest("SHA-256",view));
        const hex=Array.from(hash,b=>b.toString(16).padStart(2,"0")).join("");
        if(hex!==item.entry.sha256)throw new Error("Benchmark asset integrity failure: "+name);
        return JSON.parse(decoder.decode(view));
      }
    };
  }
  return {load,url};
})();
if(typeof module!=="undefined")module.exports=BenchBranchData;

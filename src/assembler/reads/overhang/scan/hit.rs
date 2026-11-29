use super::match_hit;
use super::{Hit, Reads};

// Collect extending reads from one anchor's posting list. A hit whose anchor
// is too late cannot leave a suffix, so it is rejected before dedup bookkeeping
// or exact-overlap comparison. The bound is necessary: matching_suffix accepts
// only pos < read.len() - (contig.len() - q), and read.len() <= max_read_len.
pub(super) fn collect(
    contig: &[u8],
    reads: &Reads,
    hits: &[Hit],
    q: usize,
    used: &mut [u64],
    ext: &mut Vec<Vec<u8>>,
    ids: &mut Vec<u32>,
) {
    for hit in hits {
        if hit.pos as usize >= reads.max_read_len.saturating_sub(contig.len() - q) {
            continue;
        }
        let id = (hit.read / 2) as usize;
        let bit = 1u64 << (id % 64);
        if used[id / 64] & bit != 0 {
            continue;
        }
        let Some(extension) =
            match_hit::matching_suffix(contig, &reads.seqs[hit.read as usize], q, hit.pos as usize)
        else {
            continue;
        };
        used[id / 64] |= bit;
        ext.push(extension.to_vec());
        ids.push(id as u32);
    }
}

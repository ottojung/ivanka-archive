use super::{encode, match_hit, Hit, Reads, K};

// Oracle for the pre-filter hit walk; independent of scan::hit::collect.
pub(super) fn old(reads: &Reads, contig: &[u8]) -> (Vec<Vec<u8>>, Vec<u32>) {
    if contig.len() < K {
        return (Vec::new(), Vec::new());
    }
    let start = contig
        .len()
        .saturating_sub(reads.max_read_len.saturating_sub(1));
    let mut used = vec![0u64; reads.seqs.len().div_ceil(2).div_ceil(64)];
    let (mut ext, mut ids) = (Vec::new(), Vec::new());
    for q in start..=contig.len() - K {
        let Some(key) = encode(&contig[q..q + K]) else {
            continue;
        };
        let Some(hits) = reads.index.get(&key) else {
            continue;
        };
        if hits.len() > 50000 {
            continue;
        }
        for Hit { read, pos } in hits {
            let id = read / 2;
            let word = id as usize / 64;
            let bit = 1u64 << (id as usize % 64);
            if used[word] & bit != 0 {
                continue;
            }
            let Some(e) =
                match_hit::matching_suffix(contig, &reads.seqs[*read as usize], q, *pos as usize)
            else {
                continue;
            };
            used[word] |= bit;
            ext.push(e.to_vec());
            ids.push(id);
        }
    }
    (ext, ids)
}

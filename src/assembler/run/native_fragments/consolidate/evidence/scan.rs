use super::{overlap, rolling_canonical_kmers, HashMap, HashSet, Reads};

fn identity<'a>(a: &'a [u8], b: &'a [u8]) -> &'a [u8] {
    a.min(b)
}

/// Each distinct original mate-pair identity votes once per local k-mer.
/// Count only keys requested by possible consolidations; no hidden truth
/// and no claim that distinct sequences imply distinct original molecules.
pub(super) fn collect(
    reads: &Reads,
    wanted: &HashSet<Vec<u8>>,
    counts: &mut HashMap<u64, usize>,
) -> (usize, HashSet<Vec<u8>>) {
    let mut pairs = HashSet::new();
    let mut witnessed = HashSet::new();
    let mut local = HashSet::new();
    for pair in reads.seqs.chunks_exact(4) {
        let a = identity(&pair[0], &pair[1]);
        let b = identity(&pair[2], &pair[3]);
        if !pairs.insert((a.min(b), a.max(b))) {
            continue;
        }
        local.clear();
        for read in [&pair[0], &pair[2]] {
            local.extend(rolling_canonical_kmers(read).filter(|k| counts.contains_key(k)));
        }
        for k in &local {
            *counts.get_mut(k).expect("requested key") += 1;
        }
        for seq in [a, b] {
            if wanted.contains(seq) {
                witnessed.insert(seq.to_vec());
            }
        }
        for (read, mate) in [(&pair[0], &pair[2]), (&pair[2], &pair[0])] {
            if let Some(seq) = overlap::unique(read, mate) {
                if wanted.contains(&seq) {
                    witnessed.insert(seq);
                }
            }
        }
    }
    (pairs.len(), witnessed)
}

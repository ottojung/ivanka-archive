use super::{rare, rc, HashMap};

/// Ambiguous anchored placements across different seeds, offsets or strands
/// cannot establish a locally rare shadow. Keep such contigs unchanged.
pub(super) fn unique_rare(seq: &[u8], seeds: &[Vec<u8>], counts: &HashMap<u64, u32>) -> bool {
    const K: usize = 31;
    if seq.len() < 2 * K {
        return false;
    }
    let reverse = rc(seq);
    let mut placement = None;
    for seed in seeds {
        for s in [seq, reverse.as_slice()] {
            if s.len() > seed.len() {
                continue;
            }
            for old in seed.windows(s.len()) {
                if old[..K] != s[..K] && old[old.len() - K..] != s[s.len() - K..] {
                    continue;
                }
                if placement.is_some() {
                    return false;
                }
                placement = Some((s, old));
            }
        }
    }
    let Some((s, old)) = placement else {
        return false;
    };
    let mut differences = old
        .iter()
        .zip(s)
        .enumerate()
        .filter_map(|(i, (a, b))| (a != b).then_some(i));
    let Some(pos) = differences.next() else {
        return false;
    };
    differences.next().is_none() && rare(s, old, pos, counts)
}

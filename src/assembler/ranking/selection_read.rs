//! Ordinary ranking selection WITH bounded read-derived exclusive evidence.
//! No single-SNV alternative is promoted; that stays in the separate audit.

use super::{exclusive, ranked_candidates, redundancy, report, HashMap, HashSet};

pub(crate) fn select_with_read_evidence(
    seqs: Vec<Vec<u8>>,
    counts: Vec<usize>,
    n: usize,
    protected: usize,
    sampled: &HashMap<u64, u32>,
) -> Vec<Vec<u8>> {
    let mut retained = Vec::new();
    let mut represented = HashSet::new();
    let mut support = Vec::new();
    let (mut duplicates, mut no_extension) = (0usize, 0usize);
    for (index, (seq, count)) in ranked_candidates(seqs, counts, n, protected) {
        if retained.len() >= n {
            break;
        }
        let is_seed = index < protected;
        if !is_seed && count == 0 {
            no_extension += 1;
            continue;
        }
        let (valid, shared, shadow) = redundancy::overlap(&seq, &represented, &retained);
        let keys = if !is_seed && valid > 0 && shared * 20 >= valid * 19 {
            exclusive::exclusive_support(&seq, &represented, sampled)
        } else {
            0
        };
        if exclusive::withhold(is_seed, valid, shared, shadow, keys) {
            duplicates += 1;
            continue;
        }
        redundancy::represent(&seq, &mut represented);
        retained.push(seq);
        support.push(count);
    }
    report::finish(retained, Vec::new(), duplicates, no_extension).0
}

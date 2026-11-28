//! Base-anchored ordinary selection. The strict base result is retained
//! first and unchanged; per-path private read evidence may only APPEND paths.
//! No truth, reference, family label or score reaches this module.

use super::{exclusive, ranked_candidates, redundancy, select_supported_contigs, HashMap, HashSet};

/// Strict base contigs first, then read-evidence-only paths ranked by their
/// distinct private read-supported 31-mers, plus the count of base contigs
/// that no additive path may displace.
pub(crate) fn select_with_read_evidence(
    seqs: Vec<Vec<u8>>,
    counts: Vec<usize>,
    n: usize,
    protected: usize,
    sampled: &HashMap<u64, u32>,
) -> (Vec<Vec<u8>>, usize) {
    let base = select_supported_contigs(seqs.clone(), counts.clone(), n, protected);
    let anchor = base.len();
    let mut represented = HashSet::new();
    for seq in &base {
        redundancy::represent(seq, &mut represented);
    }
    let mut added: Vec<(usize, usize, Vec<u8>)> = Vec::new();
    for (index, (seq, support)) in ranked_candidates(seqs, counts, n, protected) {
        if base.len() + added.len() >= n {
            break;
        }
        if index < protected || support == 0 {
            continue;
        }
        let keys = exclusive::exclusive_support(&seq, &represented, sampled);
        if keys >= exclusive::EXCLUSIVE_EVIDENCE_FLOOR {
            redundancy::represent(&seq, &mut represented);
            added.push((keys, index, seq));
        }
    }
    added.sort_unstable_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    let mut out = base;
    out.extend(added.into_iter().map(|(_, _, seq)| seq));
    (out, anchor)
}

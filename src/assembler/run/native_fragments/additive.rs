use super::represent;
use std::collections::HashSet;

/// Fill only the slots left by the unchanged baseline allocation.
///
/// Candidates stay intact: represented regions are neither trimmed nor
/// replaced. Ranking is by unique canonical 31-mer identities contributed,
/// then by distinct observed-pair support. Deterministic ranked order and a
/// strict improvement test keep ties stable.
pub(super) fn fill(
    contigs: &mut Vec<Vec<u8>>,
    represented: &mut HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
    limit: usize,
) -> usize {
    let mut added = 0;
    while contigs.len() < limit {
        let mut best: Option<(usize, usize, usize)> = None;
        for (index, (seq, support)) in candidates.iter().enumerate() {
            let novel = represent::novel_count(represented, seq);
            if novel == 0 {
                continue;
            }
            if best.is_none_or(|(n, s, _)| (novel, *support) > (n, s)) {
                best = Some((novel, *support, index));
            }
        }
        let Some((_, _, index)) = best else { break };
        let chosen = candidates[index].0.clone();
        eprintln!(
            "IVANKA_NATIVE_FRAGMENT_ADDED_UNIQUE novel_kmers={} len={}",
            represent::novel_count(represented, &chosen),
            chosen.len()
        );
        represent::cover(represented, &chosen);
        contigs.push(chosen);
        added += 1;
    }
    added
}

use super::{overlap, rolling_canonical_kmers, HashMap, HashSet};

/// Rank verified fragments by their weakest locally observed context.
pub(super) fn eligible(
    candidates: &[(Vec<u8>, usize)],
    witnessed: &HashSet<Vec<u8>>,
    counts: &HashMap<u64, usize>,
    total: usize,
) -> Vec<(Vec<u8>, usize)> {
    let mut eligible = candidates
        .iter()
        .filter_map(|(seq, _)| {
            if !witnessed.contains(&overlap::canonical(seq)) {
                return None;
            }
            let floor = rolling_canonical_kmers(seq).map(|k| counts[&k]).min()?;
            (floor >= 15 && floor.saturating_mul(100) >= total).then(|| (seq.clone(), floor))
        })
        .collect::<Vec<_>>();
    eligible.sort_by(|a, b| {
        b.1.cmp(&a.1)
            .then_with(|| b.0.len().cmp(&a.0.len()))
            .then_with(|| a.0.cmp(&b.0))
    });
    eligible
}

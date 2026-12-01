use super::{choose, rc, rolling_canonical_kmers, Reads};
use std::collections::{HashMap, HashSet};

mod overlap;
mod scan;

/// First discard candidates that cannot consolidate two original slots.
/// Exact byte containment is transitive, so later replacements cannot turn
/// an initially ineligible candidate into a new consolidation opportunity.
pub(super) fn eligible(
    contigs: &[Vec<u8>],
    candidates: &[(Vec<u8>, usize)],
    protected: usize,
    reads: &Reads,
) -> Vec<(Vec<u8>, usize)> {
    let mut wanted = HashSet::new();
    let mut counts = HashMap::new();
    for (seq, _) in candidates {
        if seq.len() < 31 || seq.iter().any(|b| !b"ACGT".contains(b)) {
            continue;
        }
        if choose::slots(contigs, seq, protected).len() < 2
            && choose::slots(contigs, &rc(seq), protected).len() < 2
        {
            continue;
        }
        wanted.insert(overlap::canonical(seq));
        for k in rolling_canonical_kmers(seq) {
            counts.insert(k, 0usize);
        }
    }
    if wanted.is_empty() {
        return Vec::new();
    }
    let (total, witnessed) = scan::collect(reads, &wanted, &mut counts);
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

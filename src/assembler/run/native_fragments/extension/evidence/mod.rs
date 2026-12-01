use super::{choose, rc, rolling_canonical_kmers, Reads};
use std::collections::{HashMap, HashSet};

mod overlap;
mod rank;
mod scan;

/// All eventual extensions contain an original slot by transitivity.
/// Exclude repeated/ambiguous keys; require complete witnessed fragments
/// plus local votes, not inflated marginal anchor support.
pub(super) fn eligible(
    contigs: &[Vec<u8>],
    candidates: &[(Vec<u8>, usize)],
    reads: &Reads,
) -> Vec<(Vec<u8>, usize)> {
    eligible_for(candidates, reads, |seq| {
        contigs
            .iter()
            .any(|old| choose::containing(old, seq).is_some())
    })
}

/// The same witness and local-support contract applies to all refill choices.
pub(in super::super) fn eligible_for(
    candidates: &[(Vec<u8>, usize)],
    reads: &Reads,
    accept: impl Fn(&[u8]) -> bool,
) -> Vec<(Vec<u8>, usize)> {
    let mut wanted = HashSet::new();
    let mut counts = HashMap::new();
    for (seq, _) in candidates {
        if seq.len() < 31 || seq.iter().any(|b| !b"ACGT".contains(b)) {
            continue;
        }
        if !accept(seq) {
            continue;
        }
        let keys: HashSet<_> = rolling_canonical_kmers(seq).collect();
        if keys.len() != seq.len() - 30 {
            continue;
        }
        wanted.insert(overlap::canonical(seq));
        for k in keys {
            counts.insert(k, 0usize);
        }
    }
    if wanted.is_empty() {
        return Vec::new();
    }
    let (total, witnessed) = scan::collect(reads, &wanted, &mut counts);
    rank::eligible(candidates, &witnessed, &counts, total)
}

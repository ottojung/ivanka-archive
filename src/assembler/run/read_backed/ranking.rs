//! Reference-blind path ranking. An additive path may be chosen only when it
//! covers every canonical 31-mer of the base anchor, so an already-retained
//! abundant truth can never be dropped or replaced.

use super::scoring::Statistics;
use super::{rolling_canonical_kmers, Reads, EXCLUSIVE_EVIDENCE_FLOOR};
use std::cmp::Ordering;
use std::collections::HashSet;

/// Read-covered breadth squared, weighted by supporting original fragments.
fn compare(a: usize, b: usize, contigs: &[Vec<u8>], stats: &Statistics) -> Ordering {
    let (x, y) = (stats.coverage[a] as u128, stats.coverage[b] as u128);
    let (p, q) = (stats.pairs[a] as u128, stats.pairs[b] as u128);
    let (m, n) = (
        contigs[a].len().saturating_sub(30).max(1) as u128,
        contigs[b].len().saturating_sub(30).max(1) as u128,
    );
    let ratio = (y * y * q * m).cmp(&(x * x * p * n));
    ratio
        .then_with(|| (y * q).cmp(&(x * p)))
        .then_with(|| y.cmp(&x))
        .then_with(|| q.cmp(&p))
        .then_with(|| contigs[b].len().cmp(&contigs[a].len()))
        .then_with(|| a.cmp(&b))
}

pub(super) fn best(contigs: &[Vec<u8>], stats: &Statistics) -> usize {
    (0..contigs.len())
        .min_by(|&a, &b| compare(a, b, contigs, stats))
        .expect("caller requires at least one contig")
}

/// Rank by distinct read-supported private 31-mers, requiring a strict
/// coverage superset of the anchor; the anchor is always eligible at zero.
pub(super) fn monotone_best(contigs: &[Vec<u8>], anchor: usize, reads: &Reads) -> usize {
    let base: HashSet<u64> = rolling_canonical_kmers(&contigs[anchor]).collect();
    let mut chosen = anchor;
    let mut most = 0usize;
    for (index, seq) in contigs.iter().enumerate() {
        if index == anchor {
            continue;
        }
        let keys: HashSet<u64> = rolling_canonical_kmers(seq).collect();
        if !base.is_subset(&keys) {
            continue;
        }
        let private = keys
            .iter()
            .filter(|k| !base.contains(*k) && reads.seed_counts.get(*k).is_some_and(|&v| v >= 3))
            .count();
        if private >= EXCLUSIVE_EVIDENCE_FLOOR && private > most {
            chosen = index;
            most = private;
        }
    }
    chosen
}

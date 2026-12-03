use super::{extension, rank, Reads};

/// Minimum number of distinct observed pairs supporting a retained fragment.
pub(super) const MIN_SUPPORT: usize = 15;

/// Minimum share of the library's distinct observed pairs for a fragment.
/// Trace components (for example contamination) must not consume contig slots.
pub(super) const MIN_SHARE_NUMERATOR: usize = 1;
pub(super) const MIN_SHARE_DENOMINATOR: usize = 100;

/// Rank complete read identities by distinct observed-pair votes. A joined
/// fragment must separately have a full unambiguous witness and sufficient
/// local support; its score is its weakest observed canonical context,
/// not the marginal vote count of either constituent read.
pub(super) fn ranked(reads: &Reads) -> Vec<(Vec<u8>, usize)> {
    let (support, total) = rank::counts(reads);
    let mates = rank::pairs(reads);
    let mut direct = Vec::new();
    let mut joined = Vec::new();
    for (id, (original, n)) in support {
        if n < MIN_SUPPORT
            || n.saturating_mul(MIN_SHARE_DENOMINATOR) < total.saturating_mul(MIN_SHARE_NUMERATOR)
            || !rank::has_kmers(id)
        {
            continue;
        }
        let mate = mates.get(id).map(|&(_, mate)| mate);
        let merged = rank::merge(original, mate);
        if merged.len() > original.len() {
            joined.push((merged, n));
        }
        direct.push((original.to_vec(), n));
    }
    direct.extend(extension::evidence::eligible_for(&joined, reads, |_| true));
    direct.sort_by(|a, b| {
        b.1.cmp(&a.1)
            .then_with(|| b.0.len().cmp(&a.0.len()))
            .then_with(|| a.0.cmp(&b.0))
    });
    direct
}

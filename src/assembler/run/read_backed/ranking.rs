use super::scoring::Statistics;
use std::cmp::Ordering;

/// Read-covered breadth squared with a bounded bonus for coherent original pairs.
fn compare(a: usize, b: usize, contigs: &[Vec<u8>], stats: &Statistics) -> Ordering {
    let (x, y) = (stats.coverage[a] as u128, stats.coverage[b] as u128);
    let (p, q) = (stats.pairs[a] as u128, stats.pairs[b] as u128);
    let (m, n) = (
        contigs[a].len().saturating_sub(30).max(1) as u128,
        contigs[b].len().saturating_sub(30).max(1) as u128,
    );
    let coherent_p = p + stats.coherent_pairs[a] as u128;
    let coherent_q = q + stats.coherent_pairs[b] as u128;
    let bonus_ratio = (y * y * coherent_q * m).cmp(&(x * x * coherent_p * n));
    let ratio = (y * y * q * m).cmp(&(x * x * p * n));
    bonus_ratio
        .then(ratio)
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

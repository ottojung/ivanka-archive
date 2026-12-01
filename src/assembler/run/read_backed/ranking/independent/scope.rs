use super::{compatibility, Statistics, K};

pub(super) fn eligible(
    contigs: &[Vec<u8>],
    emitted: &[u8],
    stats: &Statistics,
    primary: usize,
) -> (Vec<compatibility::Keys>, Vec<bool>) {
    let keys: Vec<_> = contigs
        .iter()
        .enumerate()
        .map(|(i, seq)| compatibility::Keys::new(if i == primary { emitted } else { seq }))
        .collect();
    let eligible = contigs
        .iter()
        .enumerate()
        .map(|(i, seq)| {
            i == primary
                || (seq.len() >= 500
                    && seq.len() <= emitted.len() / 4
                    && stats.coverage[i] * 5 >= (seq.len() - K + 1) * 4
                    && keys[primary].disjoint(&keys[i]))
        })
        .collect::<Vec<_>>();
    (keys, eligible)
}

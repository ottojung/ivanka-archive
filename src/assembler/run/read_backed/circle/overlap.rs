/// A closed path repeats an exact suffix at its beginning.
pub(super) fn length(sequence: &[u8], min: usize, max: usize) -> Option<usize> {
    (min..=max.min(sequence.len() / 2))
        .rev()
        .find(|&n| sequence[..n] == sequence[sequence.len() - n..])
}

// Large composite-path period evidence. Generic bounds only: no truth, genome
// size, family or case identity enters this detector.
use super::{rolling_canonical_kmers, Reads, K};
const MIN_LEN: usize = 12_000;
const MIN_PERIOD: usize = 1_500;
const STRIDE: usize = 8;
const OVERLAP: usize = 512;

pub(crate) fn detect(seq: &[u8], reads: &Reads) -> Option<(usize, usize)> {
    let keys: Vec<u64> = rolling_canonical_kmers(seq).collect();
    let floor = MIN_PERIOD.max(reads.max_read_len.saturating_mul(4));
    if seq.len() < MIN_LEN || keys.len() <= floor + K {
        return None;
    }
    let mut best = None;
    for period in floor..keys.len() - MIN_PERIOD {
        let support = (0..keys.len() - period)
            .step_by(STRIDE)
            .filter(|&i| {
                keys[i] == keys[i + period]
                    && reads.seed_counts.get(&keys[i]).is_some_and(|&v| v >= 3)
            })
            .count()
            * STRIDE;
        if support >= 128 && best.map_or(true, |(_, s)| support > s) {
            best = Some((period, support));
        }
    }
    best
}

pub(crate) fn windows(len: usize, period: usize) -> Vec<(usize, usize)> {
    let overlap = OVERLAP.min(period.saturating_sub(K)).max(K - 1);
    let mut out = vec![(0, (period + overlap).min(len))];
    let second = period.saturating_sub(overlap);
    if second < len {
        out.push((second, len));
    }
    out
}

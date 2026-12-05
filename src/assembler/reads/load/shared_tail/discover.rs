use super::{
    counts::{end_counts, preceding},
    evidence::{diverse, major, rare_internal},
    Pair,
};
const MIN_PAIRS: usize = 512;
const MIN_TAIL: usize = 16;
const MAX_TAIL: usize = 48;
/// A single shared motif or no decision. Require at least one quarter of
/// sampled reads in each mate orientation, before AND after extension.
pub(in super::super) fn discover(sample: &[Pair]) -> Option<Vec<u8>> {
    if sample.len() < MIN_PAIRS {
        return None;
    }
    let a = end_counts(sample, 0);
    let b = end_counts(sample, 1);
    let mut common = a.iter().filter(|(k, n)| {
        **n * 4 >= sample.len() && b.get(*k).is_some_and(|m| m * 4 >= sample.len())
    });
    let (&key, _) = common.next()?;
    if common.next().is_some() {
        return None;
    }
    let mut tail = key.to_vec();
    loop {
        let x = preceding(sample, 0, &tail);
        let y = preceding(sample, 1, &tail);
        if x.1 * 4 < sample.len() || y.1 * 4 < sample.len() {
            return None;
        }
        if tail.len() >= MAX_TAIL {
            return None;
        }
        match (major(x), major(y)) {
            (Some(i), Some(j)) if i == j => tail.insert(0, b"ACGT"[i]),
            _ => {
                return (tail.len() >= MIN_TAIL
                    && diverse(x)
                    && diverse(y)
                    && rare_internal(sample, 0, &key, x.1)
                    && rare_internal(sample, 1, &key, y.1))
                .then_some(tail);
            }
        }
    }
}

//! Avoid favouring redundant length solely because it increases pair hits.
//! Compare only broadly covered alternatives already admitted by the caller.
use super::K;
use std::collections::HashSet;

fn repeated_words(sequence: &[u8]) -> usize {
    sequence.len().saturating_sub(K - 1) - sequence.windows(K).collect::<HashSet<_>>().len()
}

mod rule;
use rule::better;
pub(super) fn prefer(
    contigs: &[Vec<u8>],
    masks: &[u16],
    eligible: &[bool],
    baseline: usize,
) -> usize {
    if !super::repeated(&contigs[baseline]) || masks.is_empty() {
        return baseline;
    }
    let lengths: Vec<_> = contigs
        .iter()
        .map(|c| c.len().saturating_sub(K - 1))
        .collect();
    let repeats: Vec<_> = contigs.iter().map(|c| repeated_words(c)).collect();
    let counts: Vec<_> = (0..contigs.len())
        .map(|i| masks.iter().filter(|&&m| m & (1 << i) != 0).count())
        .collect();
    (0..contigs.len())
        .filter(|&i| eligible[i] && better(i, baseline, &counts, &lengths, &repeats, masks.len()))
        .max_by(|&a, &b| {
            ((counts[a] as u128) * (lengths[b] as u128))
                .cmp(&((counts[b] as u128) * (lengths[a] as u128)))
                .then_with(|| b.cmp(&a))
        })
        .unwrap_or(baseline)
}

#[cfg(test)]
mod tests;

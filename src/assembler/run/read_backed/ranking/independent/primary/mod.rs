//! Experiment: corroborate a long, repeated primary with complete mate placements.
use super::{evidence, Reads, Statistics, K};
use std::collections::HashSet;
#[path = "primary_choice.rs"]
mod choice;
use choice::choose;
mod density;

fn repeated(seq: &[u8]) -> bool {
    let windows = seq.len().saturating_sub(K - 1);
    let unique = seq.windows(K).collect::<HashSet<_>>().len();
    windows > 0 && (windows - unique) * 100 >= windows * 2
}

pub(in super::super::super) fn prefer(
    contigs: &[Vec<u8>],
    reads: &Reads,
    stats: &Statistics,
    primary: usize,
) -> usize {
    if contigs.len() < 2
        || contigs.len() > 16
        || contigs[primary].len() < 2500
        || !repeated(&contigs[primary])
    {
        return primary;
    }
    let length = contigs[primary].len();
    let eligible: Vec<_> = contigs
        .iter()
        .enumerate()
        .map(|(i, seq)| {
            i == primary
                || (seq.len() * 5 >= length * 4
                    && stats.coverage[i] * 100 >= (seq.len() - K + 1) * 95)
        })
        .collect();
    if eligible.iter().filter(|&&e| e).count() < 2 {
        return primary;
    }
    let masks = evidence::masks(contigs, reads, &eligible, None);
    let paired = choose(&masks, &eligible, primary);
    let best = density::prefer(contigs, &masks, &eligible, paired);
    if best != primary {
        eprintln!("IVANKA_PRIMARY_COMPLETE_PAIR previous={primary} selected={best}");
    }
    best
}

#[cfg(test)]
#[path = "primary_tests.rs"]
mod tests;

//! Estimate disjoint component abundance using uniquely assignable individual mates.
use super::{choice, placement::Index, Entry, Reads, Statistics, K};
use std::collections::HashSet;
mod counts;
mod select;
mod threshold;
use counts::single_counts;
pub(super) use select::{choose, emit};

fn disjoint(a: &[u8], b: &[u8]) -> bool {
    let words: HashSet<_> = a.windows(K).collect();
    let other = crate::assembler::run::rc(b);
    let shared = |s: &[u8]| s.windows(K).filter(|w| words.contains(w)).count();
    (shared(b) + shared(&other)) * 20 <= b.len() - K + 1
}

fn supplement(
    contigs: &[Vec<u8>],
    reads: &Reads,
    stats: &Statistics,
    eligible: &[bool],
    primary: usize,
    sequence: &[u8],
    masks: &[u16],
) -> Option<usize> {
    let mut others = (0..eligible.len()).filter(|&i| i != primary && eligible[i]);
    let i = others.next()?;
    if others.next().is_some()
        || stats.coverage[i] * 100 < (contigs[i].len() - K + 1) * 95
        || !disjoint(sequence, &contigs[i])
    {
        return None;
    }
    let placed = masks.iter().filter(|&&m| m != 0).count();
    let exact = masks.iter().filter(|&&m| m == 1 << i).count();
    if exact < 100 || exact * 10 < placed || placed * 4 < masks.len() {
        return None;
    }
    let counts = single_counts(&Index::new(sequence), &Index::new(&contigs[i]), reads);
    let assigned = counts[1] + counts[2];
    eprintln!("IVANKA_SINGLE_MATE component={i} complete={exact}/{placed} single={counts:?}");
    (assigned * 3 >= masks.len() * 2
        && counts[3] * 100 <= masks.len()
        && ((placed * 3 >= masks.len() * 2 && threshold::near_boundary(counts[2], assigned))
            || threshold::strong_agreement(exact, placed, counts[2], assigned)))
    .then_some(i)
}

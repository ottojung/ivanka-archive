//! Read-supported 31-mers private to one interval of a contig.
//! Only the contig's own sequence and original-read depth are consulted.

use super::K;
use std::collections::HashSet;

type Word = [u8; K];

fn reverse(word: Word) -> Word {
    let mut out = [0u8; K];
    for (index, base) in word.iter().rev().enumerate() {
        out[index] = match base {
            b'A' => b'T',
            b'C' => b'G',
            b'G' => b'C',
            _ => b'A',
        };
    }
    out
}

fn canonical(window: &[u8]) -> Option<Word> {
    let word: Word = window.try_into().ok()?;
    Some(word.min(reverse(word)))
}

fn keys(sequence: &[u8], from: usize, to: usize) -> HashSet<Word> {
    (from..to.saturating_sub(K - 1))
        .filter_map(|at| canonical(&sequence[at..at + K]))
        .collect()
}

/// Count read-supported 31-mers in this interval absent from the other.
pub(in crate::assembler::run::read_backed) fn count(
    sequence: &[u8],
    depth: &[u32],
    interval: (usize, usize),
    other: (usize, usize),
) -> usize {
    let seen = keys(sequence, other.0, other.1);
    (interval.0..interval.1.saturating_sub(K - 1))
        .filter(|&at| depth.get(at).is_some_and(|&value| value >= 3))
        .filter_map(|at| canonical(&sequence[at..at + K]))
        .filter(|word| !seen.contains(word))
        .count()
}

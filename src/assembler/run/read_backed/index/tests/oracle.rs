use super::K;
use std::collections::{HashMap, HashSet};

pub(super) fn reverse(s: &[u8]) -> Vec<u8> {
    s.iter()
        .rev()
        .map(|&b| match b {
            b'A' => b'T',
            b'C' => b'G',
            b'G' => b'C',
            b'T' => b'A',
            _ => b'N',
        })
        .collect()
}

pub(super) fn sequence(n: usize, mut state: u64) -> Vec<u8> {
    (0..n)
        .map(|_| {
            state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
            b"ACGT"[(state >> 62) as usize]
        })
        .collect()
}

/// Independent, intentionally unbounded two-orientation reference oracle.
pub(super) fn legacy(contigs: &[Vec<u8>]) -> HashMap<Vec<u8>, Vec<(usize, usize)>> {
    let mut result = HashMap::<Vec<u8>, Vec<_>>::new();
    for (i, seq) in contigs.iter().enumerate() {
        for (pos, w) in seq.windows(K).enumerate() {
            if !w.iter().all(|b| b"ACGT".contains(b)) {
                continue;
            }
            result.entry(w.to_vec()).or_default().push((i, pos));
            result.entry(reverse(w)).or_default().push((i, pos));
        }
    }
    result.retain(|_, locations| {
        let mut counts = HashMap::new();
        for &(i, _) in locations.iter() {
            *counts.entry(i).or_insert(0usize) += 1;
        }
        let ambiguous: HashSet<_> = counts
            .into_iter()
            .filter_map(|(i, n)| (n > 8).then_some(i))
            .collect();
        locations.retain(|(i, _)| !ambiguous.contains(i));
        !locations.is_empty()
    });
    result
}

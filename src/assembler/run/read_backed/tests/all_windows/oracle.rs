use super::{rc, scoring, K};
use std::collections::{HashMap, HashSet};

pub(super) fn sequence(n: usize, mut state: u64) -> Vec<u8> {
    (0..n)
        .map(|_| {
            state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
            b"ACGT"[(state >> 62) as usize]
        })
        .collect()
}

pub(super) fn count(contigs: &[Vec<u8>], pairs: &[(Vec<u8>, Vec<u8>)]) -> scoring::Statistics {
    let mut hits = HashMap::<Vec<u8>, Vec<(usize, usize)>>::new();
    let mut depth = vec![];
    for (c, seq) in contigs.iter().enumerate() {
        depth.push(vec![0; seq.len().saturating_sub(K - 1)]);
        for (p, w) in seq.windows(K).enumerate() {
            if w.iter().all(|b| b"ACGT".contains(b)) {
                hits.entry(w.to_vec()).or_default().push((c, p));
                hits.entry(rc(w)).or_default().push((c, p));
            }
        }
    }
    hits.retain(|_, v| v.len() <= 8);
    let mut count = vec![0; contigs.len()];
    for (a, b) in pairs {
        let mut observed = vec![HashSet::new(); contigs.len()];
        for w in a.windows(K).chain(b.windows(K)) {
            for &(c, p) in hits.get(w).into_iter().flatten() {
                observed[c].insert(p);
            }
        }
        for (c, positions) in observed.into_iter().enumerate() {
            if positions.len() >= 2 {
                count[c] += 1;
                for p in positions {
                    depth[c][p] += 1;
                }
            }
        }
    }
    let coverage = depth
        .iter()
        .map(|d| d.iter().filter(|&&v| v >= 3).count())
        .collect();
    scoring::Statistics {
        depth,
        pairs: count,
        coverage,
    }
}

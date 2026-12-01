//! Retain separately witnessed disjoint paths without asserting genome membership.
use super::{rolling_canonical_kmers, K};
use std::collections::HashSet;

pub(super) struct Keys(HashSet<u64>);

impl Keys {
    pub(super) fn new(seq: &[u8]) -> Self {
        Self(rolling_canonical_kmers(seq).collect())
    }

    pub(super) fn disjoint(&self, other: &Self) -> bool {
        let smaller = self.0.len().min(other.0.len());
        let shared = self.0.intersection(&other.0).count();
        smaller >= 4 * K && shared * 20 <= smaller
    }

    pub(super) fn disjoint_from_selected(sets: &[Self], index: usize, mask: u16) -> bool {
        sets.iter()
            .enumerate()
            .all(|(i, other)| mask & (1 << i) == 0 || sets[index].disjoint(other))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sequence(mut seed: u64) -> Vec<u8> {
        (0..800)
            .map(|_| {
                seed ^= seed << 13;
                seed ^= seed >> 7;
                seed ^= seed << 17;
                b"ACGT"[(seed & 3) as usize]
            })
            .collect()
    }
    #[test]
    fn disjoint_not_homologous_or_low_complexity() {
        let primary = sequence(123);
        let disjoint = sequence(456);
        let mut related = primary.clone();
        related[600..].copy_from_slice(&disjoint[600..]);
        assert!(!Keys::new(&primary).disjoint(&Keys::new(&related)));
        assert!(Keys::new(&primary).disjoint(&Keys::new(&disjoint)));
        assert!(!Keys::new(&primary).disjoint(&Keys::new(&vec![b'A'; 800])));
    }
}

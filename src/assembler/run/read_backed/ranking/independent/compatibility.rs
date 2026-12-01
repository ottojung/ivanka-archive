//! Scope additional homologous paths to an observed shared core.
//! Disjoint paths cannot establish their relative genome membership.
use super::{rolling_canonical_kmers, K};
use std::collections::HashSet;

pub(super) struct Keys(HashSet<u64>);

impl Keys {
    pub(super) fn new(seq: &[u8]) -> Self {
        Self(rolling_canonical_kmers(seq).collect())
    }

    pub(super) fn compatible(&self, seq: &[u8]) -> bool {
        let other = Self::new(seq);
        let shared = self.0.intersection(&other.0).count();
        shared >= 4 * K && shared * 2 >= self.0.len().min(other.0.len())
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
    fn shared_core_not_disjoint_fragments_or_repeated_keys() {
        let primary = sequence(123);
        let disjoint = sequence(456);
        let mut related = primary.clone();
        related[600..].copy_from_slice(&disjoint[600..]);
        assert!(Keys::new(&primary).compatible(&related));
        assert!(!Keys::new(&primary).compatible(&disjoint));
        assert!(!Keys::new(&vec![b'A'; 800]).compatible(&vec![b'A'; 800]));
    }
}

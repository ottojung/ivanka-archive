//! Distinct sampled private windows prevent short-shadow suppression of
//! a substantial, read-supported alternative. Repeated windows count once.
use super::{rolling_canonical_kmers, HashMap, HashSet, K};

pub(super) fn supported(
    seq: &[u8],
    represented: &HashSet<u64>,
    sampled: &HashMap<u64, u32>,
) -> bool {
    let mut private = HashSet::new();
    for key in rolling_canonical_kmers(seq) {
        if !represented.contains(&key) && sampled.get(&key).copied().unwrap_or(0) >= 3 {
            private.insert(key);
            if private.len() >= 4 * K {
                return true;
            }
        }
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn repeated_or_weak_keys_are_not_private_breadth() {
        let seq = vec![b'A'; 500];
        let keys = rolling_canonical_kmers(&seq).map(|k| (k, 100)).collect();
        assert!(!supported(&seq, &HashSet::new(), &keys));
    }
}

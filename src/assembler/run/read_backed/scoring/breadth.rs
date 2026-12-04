//! Count distinct supported canonical identities, not their repeated positions.
use super::{rolling_canonical_kmers, K};
use std::collections::HashSet;

pub(super) fn distinct(sequence: &[u8], depth: &[u32]) -> usize {
    debug_assert_eq!(sequence.len().saturating_sub(K - 1), depth.len());
    sequence
        .windows(K)
        .zip(depth)
        .filter(|(_, &d)| d >= 3)
        .filter_map(|(window, _)| rolling_canonical_kmers(window).next())
        .collect::<HashSet<_>>()
        .len()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repeated_forward_and_reverse_windows_count_once() {
        let mut seq = vec![b'A'; K];
        seq.push(b'N');
        seq.extend(vec![b'T'; K]);
        seq.push(b'N');
        seq.extend(vec![b'A'; K]);
        let depth = vec![3; seq.len() - K + 1];
        assert_eq!(distinct(&seq, &depth), 1);
    }

    #[test]
    fn coverage_threshold_and_invalid_windows_preserve_positions() {
        let mut seq = vec![b'A'; K];
        seq.push(b'N');
        seq.extend(vec![b'C'; K]);
        let mut depth = vec![3; seq.len() - K + 1];
        depth[0] = 2;
        assert_eq!(distinct(&seq, &depth), 1);
        *depth.last_mut().unwrap() = 0;
        assert_eq!(distinct(&seq, &depth), 0);
    }

    #[test]
    fn unique_supported_windows_are_not_penalized() {
        let mut seq = vec![b'A'; K];
        seq.extend(b"CGT");
        assert_eq!(distinct(&seq, &[3, 5, 2, 4]), 3);
        assert_eq!(distinct(b"ACGT", &[]), 0);
    }
}

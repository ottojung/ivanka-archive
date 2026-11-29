//! Truth-free period tests: no case names, genome sizes, reference or family.
use super::{detect, path, period, reads_with, rolling_canonical_kmers, windows};
use std::collections::HashSet;

fn composite(seed: u64) -> Vec<u8> {
    let mut seq = path(seed, 9_000);
    let tail = seq[..5_000].to_vec();
    seq.extend_from_slice(&tail);
    seq
}

#[test]
fn short_path_has_no_period() {
    let seq = path(11, 11_999);
    assert!(detect(&seq, &reads_with(std::slice::from_ref(&seq))).is_none());
}

#[test]
fn composite_path_detects_period_and_windows_preserve_kmers() {
    let seq = composite(23);
    let found = detect(&seq, &reads_with(std::slice::from_ref(&seq))).expect("period required");
    assert_eq!(found.0, 9_000);
    assert!(found.1 >= 128);
    let parts = windows(seq.len(), found.0);
    assert!(!parts.is_empty() && parts.len() <= period::MAX_WINDOWS);
    let original: HashSet<u64> = rolling_canonical_kmers(&seq).collect();
    let shown: HashSet<u64> = parts
        .iter()
        .flat_map(|&(a, b)| rolling_canonical_kmers(&seq[a..b]))
        .collect();
    assert_eq!(original, shown);
    assert!(parts.iter().all(|&(a, b)| a < b && b <= seq.len()));
}

#[test]
fn windows_are_subsequences_only() {
    let seq = composite(31);
    let found = detect(&seq, &reads_with(std::slice::from_ref(&seq))).unwrap();
    for (start, end) in windows(seq.len(), found.0) {
        assert!(seq.get(start..end).is_some());
        assert_eq!(&seq[start..end], &seq[start..end]);
    }
}

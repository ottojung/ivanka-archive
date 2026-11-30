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
fn one_period_pair_preserves_original_entries() {
    let a = composite(37);
    let b = composite(41);
    let reads = reads_with(&[a.clone(), b.clone()]);
    let mut selected = vec![("a".into(), a), ("b".into(), b)];
    let original = selected.clone();
    period::emit(&mut selected, &reads);
    assert_eq!(&selected[..2], &original);
    assert_eq!(selected.len(), original.len() + 2);
    assert!(selected[2..]
        .iter()
        .all(|(_, seq)| original[0].1.windows(seq.len()).any(|w| w == seq)));
    assert!(selected[2..]
        .iter()
        .all(|(header, _)| header.starts_with(">ivanka_period_1_")));
}

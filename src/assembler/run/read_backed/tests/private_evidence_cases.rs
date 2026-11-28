//! Truth-free monotonicity proof for per-path private-evidence ranking.
use super::*;

#[test]
fn private_path_wins_only_when_it_covers_every_anchor_key() {
    let anchor = path(1, 4000);
    let mut divergent = anchor.clone();
    divergent.extend_from_slice(&path(2, 4000));
    let reads = reads_with(&[anchor.clone(), divergent.clone()]);
    let contigs = vec![anchor.clone(), divergent];
    let chosen = ranking::monotone_best(&contigs, 0, &reads);
    assert_eq!(chosen, 1, "read-supported private path must be chosen");
    let won: Vec<u64> = rolling_canonical_kmers(&contigs[chosen]).collect();
    for key in rolling_canonical_kmers(&anchor) {
        assert!(won.contains(&key), "anchor key dropped by additive path");
    }
}

#[test]
fn partial_coverage_cannot_displace_the_anchor() {
    let anchor = path(1, 4000);
    let mut short = anchor.clone();
    short.truncate(2000);
    let reads = reads_with(&[anchor.clone(), short.clone()]);
    let contigs = vec![anchor, short];
    assert_eq!(ranking::monotone_best(&contigs, 0, &reads), 0);
}

#[test]
fn unsampled_private_keys_are_not_evidence() {
    let anchor = path(1, 4000);
    let mut extended = anchor.clone();
    extended.extend_from_slice(&path(2, 4000));
    let reads = reads_with(std::slice::from_ref(&anchor));
    let contigs = vec![anchor, extended];
    assert_eq!(ranking::monotone_best(&contigs, 0, &reads), 0);
}

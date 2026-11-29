#[test]
fn repeated_pairs_respect_the_scan_cap() {
    let seq = super::contig();
    let mut groups = Vec::with_capacity(4 * 80_001);
    for _ in 0..=80_000 {
        groups.extend(super::pair(&seq[..60], &seq[60..120]));
    }
    let rd = super::reads(groups, 60);
    let stats = super::super::count(
        &[seq],
        &rd,
        &super::super::super::index::build(&[super::contig()]),
    );
    assert_eq!(stats.pairs, vec![80_000]);
}

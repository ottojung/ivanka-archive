#[test]
fn same_start_pairs_cover_every_position_with_one_vote_each() {
    let seq = super::contig();
    let mate = seq[120..].to_vec();
    let mut groups = Vec::new();
    for start in (0..=120).step_by(2) {
        for _ in 0..3 {
            groups.extend(super::pair(&seq[start..start + 60], &mate));
        }
    }
    let rd = super::reads(groups, 60);
    let stats = super::super::count(
        &[seq],
        &rd,
        &super::super::super::index::build(&[super::contig()]),
    );
    assert_eq!(stats.coverage, vec![150]);
    assert_eq!(stats.pairs, vec![183]);
}

#[test]
fn nonrepeating_pairs_keep_one_vote_per_pair() {
    let seq = super::contig();
    let mate = seq[120..].to_vec();
    let mut groups = Vec::new();
    for start in (0..=120).step_by(2) {
        groups.extend(super::pair(&seq[start..start + 60], &mate));
    }
    let rd = super::reads(groups, 60);
    let stats = super::super::count(
        &[seq],
        &rd,
        &super::super::super::index::build(&[super::contig()]),
    );
    assert_eq!(stats.pairs, vec![61]);
    assert!(stats.depth[0][60] >= 3);
}

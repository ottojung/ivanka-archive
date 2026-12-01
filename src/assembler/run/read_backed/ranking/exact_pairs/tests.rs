use super::{choice, placement};

#[test]
fn strict_superset_replaces_only_with_two_independently_supported_paths() {
    // Path 0 shares the witnesses of path 1. Path 2 explains another
    // abundant set that neither old path explains.
    let mut masks = vec![0b011; 40];
    masks.extend(vec![0b100; 40]);
    masks.extend(vec![0; 20]);
    assert_eq!(choice::best(&masks, &[true; 3], [0, 1]), Some([0, 2]));
    assert_eq!(choice::best(&masks, &[true; 3], [0, 2]), None);
    assert_eq!(choice::best(&masks, &[true, true, false], [0, 1]), None);
}

#[test]
fn no_loss_and_abundance_are_both_required() {
    let mut masks = vec![0b001; 30];
    masks.extend(vec![0b010; 30]);
    masks.extend(vec![0b100; 40]);
    assert_eq!(choice::best(&masks, &[true; 3], [0, 1]), None);
    let mut masks = vec![0b011; 85];
    masks.extend(vec![0b100; 14]);
    masks.push(0);
    assert_eq!(choice::best(&masks, &[true; 3], [0, 1]), None);
}

#[test]
fn unique_full_mates_not_partial_anchors() {
    let left = b"ACGTTGCAAGTCCTAGGATCAGTCTGACGTA";
    let right = b"TGCATGACTCGATAGCTGACTGAGCCTAGCA";
    let mut seq = left.to_vec();
    seq.extend_from_slice(b"GGAC");
    seq.extend_from_slice(right);
    let idx = placement::Index::new(&seq);
    assert!(idx.inward(left, right));
    assert!(!idx.inward(right, left));
    let mut bad = left.to_vec();
    bad.push(b'T');
    assert!(!idx.inward(&bad, right));
    seq.extend_from_slice(left);
    assert!(!placement::Index::new(&seq).inward(left, right));
}

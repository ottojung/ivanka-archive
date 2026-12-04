use super::{choice, placement};

#[test]
fn independent_distinct_pairs_add_only_bounded_components() {
    let mut masks = vec![0b001; 50];
    masks.extend(vec![0b110; 30]);
    masks.extend(vec![0b100; 15]);
    masks.extend(vec![0; 5]);
    assert_eq!(choice::additional(&masks, &[true; 3], 0, 15), vec![2]);
    assert!(choice::additional(&masks, &[true; 3], 0, 0).is_empty());
    assert_eq!(
        choice::additional(&masks, &[true, true, false], 0, 1),
        vec![1]
    );
    let mut masks = vec![0b011; 85];
    masks.extend(vec![0b010; 14]);
    masks.push(0);
    assert!(choice::additional(&masks, &[true; 2], 0, 15).is_empty());
}

#[test]
fn full_unique_inward_mates_not_partial_anchors() {
    let left = b"ACGTTGCAAGTCCTAGGATCAGTCTGACGTA";
    let right = b"TGCATGACTCGATAGCTGACTGAGCCTAGCA";
    let mut seq = left.to_vec();
    seq.extend_from_slice(b"GGAC");
    seq.extend_from_slice(right);
    assert!(placement::Index::new(&seq).inward(left, right));
    assert!(!placement::Index::new(&seq).inward(right, left));
    seq.extend_from_slice(left);
    assert!(!placement::Index::new(&seq).inward(left, right));
}

#[test]
fn condition_only_when_most_pairs_are_assignable() {
    let mut masks = vec![1; 64];
    masks.extend(vec![2; 12]);
    masks.extend(vec![0; 24]);
    assert_eq!(choice::additional(&masks, &[true; 2], 0, 1), vec![1]);
    let mut masks = vec![1; 48];
    masks.extend(vec![2; 12]);
    masks.extend(vec![0; 40]);
    assert!(choice::additional(&masks, &[true; 2], 0, 1).is_empty());
    let mut masks = vec![1; 72];
    masks.extend(vec![2; 4]);
    masks.extend(vec![0; 24]);
    assert!(choice::additional(&masks, &[true; 2], 0, 1).is_empty());
}

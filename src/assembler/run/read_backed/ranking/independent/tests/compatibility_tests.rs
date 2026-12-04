use super::{choice, placement};

#[test]
fn ambiguous_compatible_pairs_do_not_prove_independence() {
    let mut exact = vec![1; 50];
    exact.extend(vec![2; 16]);
    exact.extend(vec![0; 34]);
    let mut possible = exact.clone();
    possible[50..53].fill(3);
    assert_eq!(
        choice::additional(&exact, &exact, &[true; 2], 0, 1),
        vec![1]
    );
    assert!(choice::additional(&exact, &possible, &[true; 2], 0, 1).is_empty());
}

#[test]
fn repeated_exact_placement_is_compatible_not_unique() {
    let left = b"ACGTTGCAAGTCCTAGGATCAGTCTGACGTA";
    let right = b"TGCATGACTCGATAGCTGACTGAGCCTAGCA";
    let seq = [left.as_slice(), left, right].concat();
    let index = placement::Index::new(&seq);
    assert!(!index.inward(left, right));
    assert!(index.possible_inward(left, right));
    assert!(!index.possible_inward(right, left));
    let distant = [left.as_slice(), &vec![b'N'; 2001], right].concat();
    assert!(!placement::Index::new(&distant).possible_inward(left, right));
}

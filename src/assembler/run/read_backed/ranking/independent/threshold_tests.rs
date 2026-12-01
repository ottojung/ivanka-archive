use super::{choice, identity_tests::sequence, scope, Statistics};

#[test]
fn explained_denominator_has_minimum_observation_fraction() {
    let mut masks = vec![1; 65];
    masks.extend(vec![2; 13]);
    masks.extend(vec![0; 22]);
    assert_eq!(
        choice::additional(&masks, &[true; 2], 0, 1, |_, _| true),
        vec![1]
    );
    masks.extend(vec![0; 40]);
    assert!(choice::additional(&masks, &[true; 2], 0, 1, |_, _| true).is_empty());
}

#[test]
fn reject_similar_length_disjoint_paths() {
    let contigs = vec![sequence(713), sequence(918)];
    let stats = Statistics {
        depth: vec![],
        pairs: vec![45, 45],
        coverage: vec![570, 570],
    };
    let (_, admitted) = scope::eligible(&contigs, &contigs[0], &stats, 0);
    assert_eq!(admitted, vec![true, false]);
}

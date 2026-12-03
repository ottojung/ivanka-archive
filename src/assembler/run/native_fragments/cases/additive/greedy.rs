use super::sequence;
use std::collections::HashSet;

#[test]
fn recompute_novelty_after_each_selection() {
    let a = sequence(150, 10);
    let mut b = a[..110].to_vec();
    b.extend(sequence(10, 30));
    let c = sequence(90, 50);
    let mut keys = HashSet::new();
    let mut selected = Vec::new();
    let candidates = [(b, 30), (c.clone(), 20), (a.clone(), 15)];
    assert_eq!(
        super::super::super::additive::fill(&mut selected, &mut keys, &candidates, 2),
        2
    );
    assert_eq!(selected, vec![a, c]);
}

#[test]
fn equal_novelty_and_support_preserve_candidate_order() {
    let a = sequence(60, 12);
    let b = sequence(60, 40);
    let mut keys = HashSet::new();
    let mut selected = Vec::new();
    assert_eq!(
        super::super::super::additive::fill(
            &mut selected,
            &mut keys,
            &[(b.clone(), 20), (a, 20)],
            1
        ),
        1
    );
    assert_eq!(selected, vec![b]);
}

#[test]
fn represented_canonical_keys_are_not_novel() {
    let mut keys = HashSet::new();
    let repeated = vec![b'A'; 100];
    super::super::represent::cover(&mut keys, &repeated);
    assert_eq!(super::super::represent::novel_count(&keys, &[b'T'; 90]), 0);
}

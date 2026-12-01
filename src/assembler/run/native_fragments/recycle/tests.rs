use super::{apply, represent, sequence, HashSet};

#[test]
fn recycle_keeps_protected_and_all_original_bytes() {
    let joined = sequence(270, 7);
    let seed = joined[..80].to_vec();
    let original = vec![seed.clone(), joined[..150].to_vec(), joined[120..].to_vec()];
    let novel = sequence(120, 13);
    let mut actual = original.clone();
    let mut represented = HashSet::new();
    for seq in &actual {
        represent::cover(&mut represented, seq);
    }
    let prior = represented.clone();
    apply(
        &mut actual,
        &mut represented,
        &[(joined.clone(), 20), (novel.clone(), 30)],
        1,
        3,
    );
    assert_eq!(actual, vec![seed, joined, novel]);
    assert!(prior.is_subset(&represented));
    assert!(original.iter().all(|old| actual
        .iter()
        .any(|s| s.windows(old.len()).any(|w| w == old))));
}

#[test]
fn recycle_does_not_infer_a_join_from_opposite_orientations() {
    let joined = sequence(270, 17);
    let original = vec![joined[..150].to_vec(), super::rc(&joined[120..])];
    let mut actual = original.clone();
    let mut keys = HashSet::new();
    apply(&mut actual, &mut keys, &[(joined, 20)], 0, 2);
    assert_eq!(actual, original);
}

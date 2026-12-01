use super::{apply, represent, HashSet};
use super::{rc, reads, sequence, verified};

#[test]
fn consolidation_requires_one_intact_observation_and_protects_seed() {
    let fragment = sequence(270, 17);
    let first = fragment[..150].to_vec();
    let second = fragment[120..].to_vec();
    let seed = fragment[30..150].to_vec();
    let unrelated = sequence(80, 29);
    let mut selected = vec![
        seed.clone(),
        first.clone(),
        unrelated.clone(),
        second.clone(),
    ];
    let mut represented = HashSet::new();
    for s in &selected {
        represent::cover(&mut represented, s);
    }
    let old = represented.clone();
    apply(
        &mut selected,
        &mut represented,
        &[(first, 20), (second, 20)],
        1,
    );
    assert_eq!(selected.len(), 4);
    apply(
        &mut selected,
        &mut represented,
        &[(fragment.clone(), 20)],
        1,
    );
    assert_eq!(selected, vec![seed, fragment, unrelated]);
    assert!(old.is_subset(&represented));
}

mod orientation;

mod verification;

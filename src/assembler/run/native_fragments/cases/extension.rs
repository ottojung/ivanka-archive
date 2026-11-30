use super::{extension_impl, represent};
use super::{fixtures::rc, sequence};
use std::collections::HashSet;

#[test]
fn extends_only_intact_observations_in_original_orientation() {
    let old = sequence(70, 18);
    let mut longer = sequence(40, 29);
    longer.extend(&old);
    let other = sequence(180, 83);
    let mut selected = vec![old.clone()];
    let mut represented = HashSet::new();
    represent::cover(&mut represented, &old);
    extension_impl::extend(
        &mut selected,
        &mut represented,
        &[(other, 100), (rc(&longer), 20)],
    );
    assert_eq!(selected, vec![longer]);
}

#[test]
fn keeps_existing_fragment_when_extension_adds_no_distinct_keys() {
    let old = vec![b'A'; 60];
    let mut selected = vec![old.clone()];
    let mut represented = HashSet::new();
    represent::cover(&mut represented, &old);
    extension_impl::extend(&mut selected, &mut represented, &[(vec![b'A'; 90], 20)]);
    assert_eq!(selected, vec![old]);
}

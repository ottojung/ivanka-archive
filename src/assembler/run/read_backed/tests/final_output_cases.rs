//! Truth-free regressions for final-FASTA monotonicity.
use super::{
    super::entries,
    final_output_helpers::{decorated, reads_for},
    path, reads_with,
};

#[test]
fn additive_superset_is_appended_not_substituted() {
    let anchor = path(1, 4000);
    let mut additive = anchor.clone();
    additive.extend_from_slice(&path(2, 4000));
    let reads = reads_with(&[anchor.clone(), additive.clone()]);
    let base = entries(std::slice::from_ref(&anchor), &reads, 1);
    let combined = entries(&[anchor, additive], &reads, 1);
    assert_eq!(combined.len(), base.len() + 1);
    assert_eq!(combined[0], base[0], "base anchor was re-scored");
}

#[test]
fn shared_keys_cannot_rescore_the_base_anchor() {
    let shared = b"ACGTACGTACGTACGTACGTACGTACGTACG".to_vec();
    let other = path(9, shared.len());
    let anchor = decorated(1, 6000, &shared, 5);
    let rival = decorated(2, 6000, &other, 5);
    let additive = decorated(3, 6000, &shared, 5);
    let reads = reads_for(&[shared, other]);
    let base = entries(&[anchor.clone(), rival.clone()], &reads, 2);
    let combined = entries(&[anchor, rival, additive], &reads, 2);
    assert_eq!(combined.len(), base.len() + 1);
    assert_eq!(combined[0], base[0], "additive paths changed the anchor");
}

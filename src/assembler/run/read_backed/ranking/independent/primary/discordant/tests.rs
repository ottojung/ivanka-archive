use super::prefer;

#[test]
fn shared_pairs_do_not_dilute_distinguishing_evidence() {
    let mut masks = vec![3; 200];
    masks.extend(vec![1; 100]);
    masks.extend(vec![2; 160]);
    assert_eq!(prefer(&masks, &[true, true], &[1000, 900], 0), 1);
    assert_eq!(prefer(&masks, &[true, true], &[1000, 800], 0), 0);
    assert_eq!(prefer(&masks, &[true, false], &[1000, 900], 0), 0);
    assert_eq!(prefer(&masks, &[true, true], &[1000, 1100], 0), 0);
}

#[test]
fn no_preference_when_distinguishing_evidence_is_weak() {
    let mut masks = vec![3; 200];
    masks.extend(vec![1; 100]);
    masks.extend(vec![2; 124]);
    assert_eq!(prefer(&masks, &[true, true], &[1000, 990], 0), 0);
    assert_eq!(prefer(&[3; 100], &[true, true], &[1000, 900], 0), 0);
    assert_eq!(prefer(&[2; 100], &[true, true], &[1000, 900], 0), 0);
}

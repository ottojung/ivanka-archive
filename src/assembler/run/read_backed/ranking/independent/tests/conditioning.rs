use super::choice;

#[test]
fn condition_only_when_most_pairs_are_assignable() {
    let mut masks = vec![1; 64];
    masks.extend(vec![2; 12]);
    masks.extend(vec![0; 24]);
    assert_eq!(
        choice::additional(&masks, &masks, &[true; 2], 0, 1),
        vec![1]
    );
    let mut masks = vec![1; 48];
    masks.extend(vec![2; 12]);
    masks.extend(vec![0; 40]);
    assert!(choice::additional(&masks, &masks, &[true; 2], 0, 1).is_empty());
    let mut masks = vec![1; 72];
    masks.extend(vec![2; 4]);
    masks.extend(vec![0; 24]);
    assert!(choice::additional(&masks, &masks, &[true; 2], 0, 1).is_empty());
}

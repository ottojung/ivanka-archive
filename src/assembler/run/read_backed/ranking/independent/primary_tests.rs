use super::{choose, repeated};

#[test]
fn strong_complete_pair_improvement_required() {
    let mut masks = vec![1; 40];
    masks.extend(vec![2; 49]);
    assert_eq!(choose(&masks, &[true, true], 0), 0);
    masks.push(2);
    assert_eq!(choose(&masks, &[true, true], 0), 1);
    assert_eq!(choose(&masks, &[true, false], 0), 0);
    masks.extend(vec![0; 300]);
    assert_eq!(choose(&masks, &[true, true], 0), 0);
}
#[test]
fn no_change_without_positive_evidence() {
    assert_eq!(choose(&[], &[true, true], 0), 0);
    assert_eq!(choose(&[3; 100], &[true, true], 0), 0);
}
#[test]
fn repeated_words_detected() {
    assert!(repeated(&[b'A'; 100]));
    assert!(!repeated(b"ACGT"));
}

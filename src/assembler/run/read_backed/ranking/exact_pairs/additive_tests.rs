use super::{additive, choice};

#[test]
fn additive_fallback_keeps_observed_pairs_when_replacement_would_lose_them() {
    let mut masks = vec![0b001; 30];
    masks.extend(vec![0b010; 30]);
    masks.extend(vec![0b100; 40]);
    assert_eq!(choice::best(&masks, &[true; 3], [0, 1]), None);
    assert_eq!(additive::additional(&masks, &[true; 3], [0, 1]), Some(2));
    assert_eq!(
        additive::additional(&masks, &[true, true, false], [0, 1]),
        None
    );
    let mut shared = vec![0b111; 85];
    shared.extend(vec![0b100; 14]);
    shared.push(0);
    assert_eq!(additive::additional(&shared, &[true; 3], [0, 1]), None);
    assert_eq!(additive::additional(&[], &[true; 3], [0, 1]), None);
}

use super::placement;

fn change(base: u8) -> u8 {
    if base == b'A' {
        b'C'
    } else {
        b'A'
    }
}

#[test]
fn one_substitution_per_complete_mate_but_not_two() {
    let mut x = 781_u64;
    let seq: Vec<u8> = (0..400)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect();
    let left = &seq[10..90];
    let right = &seq[160..240];
    let mut a = left.to_vec();
    let mut b = right.to_vec();
    a[1] = change(a[1]);
    b[79] = change(b[79]);
    assert!(placement::Index::new(&seq).inward(&a, &b));
    a[35] = change(a[35]);
    assert!(!placement::Index::new(&seq).inward(&a, &b));
}

#[test]
fn exact_and_one_substitution_alternatives_are_ambiguous() {
    let mut x = 917_u64;
    let mut seq: Vec<u8> = (0..400)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect();
    let left = seq[10..90].to_vec();
    let right = seq[160..240].to_vec();
    let mut other = left.clone();
    other[35] = change(other[35]);
    assert!(placement::Index::new(&seq).inward(&left, &right));
    seq.extend_from_slice(&other);
    assert!(!placement::Index::new(&seq).inward(&left, &right));
}

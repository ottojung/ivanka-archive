use super::geometry::corroborated;
fn sequence(mut x: u64, len: usize) -> Vec<u8> {
    (0..len)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect()
}
#[test]
fn only_unique_inward_exact_mates_corroborate() {
    let s = sequence(713, 900);
    let tail = sequence(919, 16);
    let read = [&s[820..], &tail].concat();
    assert!(corroborated(&s, &read, &s[700..780], &tail));
    assert!(!corroborated(&s, &read, &s[821..899], &tail));
    assert!(!corroborated(&s, &read, &sequence(44, 80), &tail));
    let duplicate = [&s[700..780], &s[..]].concat();
    assert!(!corroborated(&duplicate, &read, &s[700..780], &tail));
    let distant = [&s[..780], &sequence(999, 2000), &s[780..]].concat();
    assert!(!corroborated(&distant, &read, &s[700..780], &tail));
}

use super::canonical_kmer;
use super::{flags, HashMap};

#[test]
fn no_chained_suppression_or_order_dependence() {
    let mut rng = 37u64;
    let a: Vec<u8> = (0..160)
        .map(|_| {
            rng = rng.wrapping_mul(6364136223846793005).wrapping_add(1);
            b"ACGT"[(rng >> 62) as usize]
        })
        .collect();
    let mut b = a.clone();
    b[40] = if b[40] == b'A' { b'C' } else { b'A' };
    let mut c = b.clone();
    c[100] = if c[100] == b'A' { b'C' } else { b'A' };
    let mut counts = HashMap::new();
    for (s, n) in [(&a, 1000), (&b, 100), (&c, 10)] {
        for w in s.windows(31) {
            counts.entry(canonical_kmer(w).unwrap()).or_insert(n);
        }
    }
    assert_eq!(
        flags(&[a.clone(), b.clone(), c.clone()], &[], &counts),
        [false, true, false]
    );
    assert_eq!(flags(&[c, b, a], &[], &counts), [false, true, false]);
}

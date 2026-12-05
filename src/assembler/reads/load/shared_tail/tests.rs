use super::*;
const MOTIF: &[u8] = b"TCTGCAGACTACGTTGA";

fn fixture() -> Vec<Pair> {
    (0..512)
        .map(|i| {
            let mut a = vec![b'A'; 80];
            let mut b = vec![b'C'; 80];
            a[79] = b"ACGT"[i % 4];
            b[79] = b"TGCA"[i % 4];
            a.extend_from_slice(MOTIF);
            b.extend_from_slice(MOTIF);
            (a, b)
        })
        .collect()
}

#[test]
fn shared_tail_discovered_without_dictionary() {
    let sample = fixture();
    assert_eq!(discover(&sample).as_deref(), Some(MOTIF));
    let mut a = sample[0].0.clone();
    assert!(trim(&mut a, Some(MOTIF)));
    assert_eq!(a.len(), 80);
    let mut a = sample[0].0.clone();
    a.push(b'A');
    let original = a.clone();
    assert!(!trim(&mut a, Some(MOTIF)));
    assert_eq!(a, original);
}

#[test]
fn reject_one_mate_fixed_flank_internal_and_small_sample() {
    let sample = fixture();
    assert!(discover(&sample[..100]).is_none());
    let mut a = sample.clone();
    for p in &mut a {
        p.1.truncate(80);
    }
    assert!(discover(&a).is_none());
    let mut a = sample.clone();
    for p in &mut a {
        p.0[79] = b'A';
        p.1[79] = b'A';
    }
    assert!(discover(&a).is_none());
    let mut a = sample;
    for p in &mut a {
        p.0[0..MOTIF.len()].copy_from_slice(MOTIF);
    }
    assert!(discover(&a).is_none());
}

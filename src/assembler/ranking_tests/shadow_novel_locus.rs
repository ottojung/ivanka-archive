use super::*;
use std::collections::HashMap;

#[test]
fn short_shadow_requires_distinct_supported_private_windows() {
    let mut rng = 0x5eed_cafe_1234_5678u64;
    let long: Vec<u8> = (0..1500)
        .map(|_| {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            b"ACGT"[(rng & 3) as usize]
        })
        .collect();
    let mut alternate = long[..1060].to_vec();
    for b in &mut alternate[300..420] {
        *b = match *b {
            b'A' => b'T',
            b'T' => b'A',
            b'C' => b'G',
            _ => b'C',
        };
    }
    let run = |counts: &HashMap<u64, u32>| {
        select_supported_contigs_with_kmers(
            vec![long.clone(), alternate.clone()],
            vec![400, 180],
            16,
            0,
            counts,
        )
        .0
    };
    assert_eq!(run(&HashMap::new()).len(), 1);
    let support = alternate
        .windows(K)
        .filter_map(ranking::canonical_kmer)
        .map(|key| (key, 3))
        .collect();
    let selected = run(&support);
    assert_eq!(selected.len(), 2);
    assert!(selected.contains(&long) && selected.contains(&alternate));
}

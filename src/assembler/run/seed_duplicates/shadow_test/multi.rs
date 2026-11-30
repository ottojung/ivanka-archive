#[test]
fn multiseed_requires_unique_placement_and_rare_alternate() {
    use super::{canonical_kmer, rc, shadow, HashMap};
    let seed = b"ACGGTCTGCTTCAATGTCGGCAAGTACTAGGACTGAGTTACCGCTAGTGCATCCGATAATCAGTTATGACGATGACCTGG"
        .to_vec();
    let unrelated = vec![b'A'; seed.len()];
    let mut alt = seed.clone();
    alt[40] = if seed[40] == b'A' { b'C' } else { b'A' };
    let seeds = vec![unrelated, seed.clone()];
    let mut counts = HashMap::new();
    for w in seed.windows(31) {
        counts.insert(canonical_kmer(w).unwrap(), 100);
    }
    assert!(shadow::low_abundance(&alt, &seeds, &counts));
    assert!(shadow::low_abundance(&rc(&alt), &seeds, &counts));
    let mut ambiguous = seed.clone();
    ambiguous[38] = if seed[38] == b'A' { b'C' } else { b'A' };
    assert!(!shadow::low_abundance(
        &alt,
        &[seed.clone(), ambiguous],
        &counts
    ));
    for w in alt.windows(31) {
        counts.entry(canonical_kmer(w).unwrap()).or_insert(20);
    }
    assert!(!shadow::low_abundance(&alt, &seeds, &counts));
}

#[test]
fn low_frequency_shadow_requires_local_matched_read_evidence() {
    use super::{canonical_kmer, shadow, HashMap};
    let seed = b"ACGGTCTGCTTCAATGTCGGCAAGTACTAGGACTGAGTTACCGCTAGTGCATCCGATAATCAGTTATGACGATGACCTGG"
        .to_vec();
    let mut alt = seed.clone();
    alt[40] = if seed[40] == b'A' { b'C' } else { b'A' };
    let seeds = vec![seed.clone()];
    let mut counts = HashMap::new();
    for w in seed.windows(31) {
        counts.insert(canonical_kmer(w).unwrap(), 100);
    }
    assert!(shadow::low_abundance(&alt, &seeds, &counts));
    assert!(!shadow::low_abundance(&alt, &seeds, &HashMap::new()));
    for w in alt.windows(31) {
        counts.entry(canonical_kmer(w).unwrap()).or_insert(20);
    }
    assert!(!shadow::low_abundance(&alt, &seeds, &counts));
    assert!(!shadow::low_abundance(&alt, &[seed.clone(), seed], &counts));
}

#[test]
fn native_shadow_requires_an_emitted_strong_witness() {
    use super::{canonical_kmer, native_shadow, HashMap};
    let strong =
        b"ACGGTCTGCTTCAATGTCGGCAAGTACTAGGACTGAGTTACCGCTAGTGCATCCGATAATCAGTTATGACGATGACCTGG"
            .to_vec();
    let mut weak = strong.clone();
    weak[40] = if strong[40] == b'A' { b'C' } else { b'A' };
    let mut counts = HashMap::new();
    for w in strong.windows(31) {
        counts.insert(canonical_kmer(w).unwrap(), 100);
    }
    let contigs = vec![weak.clone(), strong];
    let mut only = vec![0];
    native_shadow::retain(&contigs, &mut only, &counts);
    assert_eq!(only, vec![0]);
    let mut both = vec![0, 1];
    native_shadow::retain(&contigs, &mut both, &counts);
    assert_eq!(both, vec![1]);
    for w in weak.windows(31) {
        counts.entry(canonical_kmer(w).unwrap()).or_insert(20);
    }
    both = vec![0, 1];
    native_shadow::retain(&contigs, &mut both, &counts);
    assert_eq!(both, vec![0, 1]);
}

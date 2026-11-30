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

#[cfg(test)]
use super::{canonical_kmer, rc, shadow, HashMap};
mod multi;

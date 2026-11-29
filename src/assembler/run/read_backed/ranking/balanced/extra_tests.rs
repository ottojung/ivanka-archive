//! Phase-negative and clonal controls for a coherent distinct haplotype.
use super::{qualifies, Statistics};

const LEN: usize = 4000;
const POS: usize = LEN - 30;

fn distinct() -> Vec<Vec<u8>> {
    let mut alt = vec![b'C'; LEN];
    alt[..100].fill(b'A');
    alt[LEN - 100..].fill(b'A');
    vec![vec![b'A'; LEN], alt]
}

fn stats(primary: u32, alt: u32, primary_pairs: usize, alt_pairs: usize) -> Statistics {
    Statistics {
        depth: vec![vec![primary; POS], vec![alt; POS]],
        pairs: vec![primary_pairs, alt_pairs],
        coverage: vec![POS; 2],
        pair_masks: Vec::new(),
        spans: Vec::new(),
    }
}

fn ok(contigs: &[Vec<u8>], evidence: &Statistics) -> bool {
    qualifies(contigs, evidence, 1, 0, 1)
}

#[test]
fn full_length_coherent_co_abundant_haplotype_qualifies() {
    assert!(ok(&distinct(), &stats(60, 59, 5000, 4900)));
}

#[test]
fn full_length_minor_component_is_not_co_abundant() {
    assert!(!ok(&distinct(), &stats(60, 20, 5000, 4900)));
    assert!(!ok(&distinct(), &stats(60, 59, 5000, 1500)));
}

#[test]
fn whole_private_replacement_is_still_rejected() {
    let contigs = vec![vec![b'A'; LEN], vec![b'C'; LEN]];
    assert!(!ok(&contigs, &stats(60, 59, 5000, 4900)));
}

#[test]
fn clonal_duplicate_is_still_rejected() {
    let contigs = vec![vec![b'A'; LEN], vec![b'A'; LEN]];
    assert!(!ok(&contigs, &stats(60, 60, 5000, 5000)));
}

#[test]
fn deeper_distinct_superposition_is_still_rejected() {
    assert!(!ok(&distinct(), &stats(60, 115, 5000, 4900)));
}

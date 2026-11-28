use super::*;
use std::collections::HashMap;

fn sequence_with_seed(len: usize, seed: u64) -> Vec<u8> {
    let mut x = seed;
    (0..len)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect()
}

fn sequence(len: usize) -> Vec<u8> {
    sequence_with_seed(len, 0x9e3779b97f4a7c15u64)
}

fn sample(seq: &[u8], depth: u32, sampled: &mut HashMap<u64, u32>) {
    for k in seq.windows(K).filter_map(super::ranking::canonical_kmer) {
        sampled.insert(k, depth);
    }
}

#[test]
fn read_supported_minority_path_survives_high_overlap() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in (0..minor.len()).step_by(37) {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    sample(&minor, 10, &mut sampled);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &sampled);
    assert_eq!(
        (kept.len(), audit.len()),
        (2, 0),
        "a distinct read-supported haplotype must not be discarded as a duplicate"
    );
}

#[test]
fn exact_duplicate_is_still_withheld() {
    let major = sequence(9000);
    let duplicate = major.clone();
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    let (kept, audit) = select_supported_contigs_with_kmers(
        vec![major, duplicate],
        vec![300, 150],
        16,
        0,
        &sampled,
    );
    assert_eq!((kept.len(), audit.len()), (1, 1));
}

#[test]
fn exclusive_kmers_without_read_support_are_not_enough() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in (0..minor.len()).step_by(37) {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    sample(&minor, 1, &mut sampled);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &sampled);
    assert_eq!(
        (kept.len(), audit.len()),
        (1, 1),
        "single-depth exclusive words are not independent evidence"
    );
}

#[test]
fn repeated_single_novel_key_does_not_meet_floor() {
    let major = sequence(9000);
    let mut candidate = major.clone();
    // Many novel POSITIONS, one novel DISTINCT canonical key. Counting
    // positions would let this fail-closed control cross the floor.
    candidate.extend(vec![b'A'; 400]);
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    sample(&candidate, 10, &mut sampled);
    let (kept, audit) = select_supported_contigs_with_kmers(
        vec![major, candidate],
        vec![300, 150],
        16,
        0,
        &sampled,
    );
    assert_eq!(
        (kept.len(), audit.len()),
        (1, 1),
        "a repeated single word is not 128 distinct loci"
    );
}

#[test]
fn phase_negative_mosaic_is_not_promoted() {
    let major = sequence(9000);
    // A second deterministic path from a different seed.
    let other = sequence_with_seed(9000, 0x2545f4914f6cdd1du64);
    let mut mosaic = major.clone();
    mosaic.splice(4500..4560, other[3000..3060].iter().copied());
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    sample(&other, 10, &mut sampled);
    sample(&mosaic, 10, &mut sampled);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, mosaic], vec![300, 150], 16, 0, &sampled);
    assert_eq!(
        (kept.len(), audit.len()),
        (1, 1),
        "a phase-negative mosaic with too little private evidence is withheld, not promoted as a phased path"
    );
}

#[test]
fn small_exclusive_set_remains_withheld() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in [1000usize, 5000] {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut sampled = HashMap::new();
    sample(&major, 10, &mut sampled);
    sample(&minor, 10, &mut sampled);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &sampled);
    assert_eq!(
        (kept.len(), audit.len()),
        (1, 1),
        "the floor is absolute, not a relative-ratio tweak"
    );
}

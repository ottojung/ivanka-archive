use super::exclusive_fixtures::{sample, sampled, sequence, sequence_with_seed};
use super::*;

#[test]
fn repeated_single_novel_key_does_not_meet_floor() {
    let major = sequence(9000);
    let mut candidate = major.clone();
    candidate.extend(vec![b'A'; 400]);
    let mut support = sampled();
    sample(&major, 10, &mut support);
    sample(&candidate, 10, &mut support);
    let (kept, audit) = select_supported_contigs_with_kmers(
        vec![major, candidate],
        vec![300, 150],
        16,
        0,
        &support,
    );
    assert_eq!((kept.len(), audit.len()), (1, 0));
}

#[test]
fn phase_negative_mosaic_is_not_promoted() {
    let major = sequence(9000);
    let other = sequence_with_seed(9000, 0x2545f4914f6cdd1du64);
    let mut mosaic = major.clone();
    mosaic.splice(4500..4560, other[3000..3060].iter().copied());
    let mut support = sampled();
    sample(&major, 10, &mut support);
    sample(&other, 10, &mut support);
    sample(&mosaic, 10, &mut support);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, mosaic], vec![300, 150], 16, 0, &support);
    assert_eq!((kept.len(), audit.len()), (1, 0));
}

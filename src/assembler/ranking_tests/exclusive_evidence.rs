use super::exclusive_fixtures::{sample, sampled, sequence};
use super::*;

#[test]
fn read_supported_minority_path_survives_high_overlap() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in (0..minor.len()).step_by(37) {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut support = sampled();
    sample(&major, 10, &mut support);
    sample(&minor, 10, &mut support);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &support);
    assert_eq!((kept.len(), audit.len()), (2, 0));
}

#[test]
fn exact_duplicate_is_still_withheld() {
    let major = sequence(9000);
    let duplicate = major.clone();
    let mut support = sampled();
    sample(&major, 10, &mut support);
    let (kept, audit) = select_supported_contigs_with_kmers(
        vec![major, duplicate],
        vec![300, 150],
        16,
        0,
        &support,
    );
    assert_eq!((kept.len(), audit.len()), (1, 0));
}

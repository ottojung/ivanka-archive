use super::exclusive_fixtures::{sample, sampled, sequence};
use super::*;

#[test]
fn exclusive_kmers_without_read_support_are_not_enough() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in (0..minor.len()).step_by(900) {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut support = sampled();
    sample(&major, 10, &mut support);
    sample(&minor, 1, &mut support);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &support);
    assert_eq!((kept.len(), audit.len()), (1, 0));
}

#[test]
fn small_exclusive_set_remains_withheld() {
    let major = sequence(9000);
    let mut minor = major.clone();
    for at in [1000usize, 5000] {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let mut support = sampled();
    sample(&major, 10, &mut support);
    sample(&minor, 10, &mut support);
    let (kept, audit) =
        select_supported_contigs_with_kmers(vec![major, minor], vec![300, 150], 16, 0, &support);
    assert_eq!((kept.len(), audit.len()), (1, 0));
}

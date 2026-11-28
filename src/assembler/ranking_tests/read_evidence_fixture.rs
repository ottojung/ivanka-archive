use super::exclusive_fixtures::sequence;
use super::read_evidence_reads::{cleanup, write_pairs};

#[test]
fn ordinary_selection_uses_bounded_read_derived_exclusive_keys() {
    let major = sequence(9000);
    let mut minor = major.clone();
    let sites = [
        500usize, 1200, 1900, 2600, 3300, 4000, 4700, 5400, 6100, 6800,
    ];
    for &at in &sites {
        minor[at] = if minor[at] == b'A' { b'C' } else { b'A' };
    }
    let dir = std::env::temp_dir();
    let (a, b) = write_pairs(&dir, &minor, &sites);
    let reads =
        super::super::reads::Reads::load(a.to_str().unwrap(), b.to_str().unwrap(), None).unwrap();
    let old = super::ranking::select_supported_contigs(
        vec![major.clone(), minor.clone()],
        vec![300, 150],
        16,
        0,
    );
    let (new, anchor) = super::ranking::select_with_read_evidence(
        vec![major, minor],
        vec![300, 150],
        16,
        0,
        &reads.seed_counts,
    );
    assert_eq!(
        (old.len(), new.len(), anchor),
        (1, 2, 1),
        "read evidence must append, never displace the strict base contig"
    );
    assert_eq!(
        new[0], old[0],
        "the already-retained abundant truth must stay first and unchanged"
    );
    cleanup(&a, &b);
}

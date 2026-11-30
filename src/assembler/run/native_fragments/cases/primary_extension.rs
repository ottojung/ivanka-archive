use super::{fixtures, sequence};

#[test]
fn protected_seed_is_unchanged_but_nonseed_can_be_extended() {
    let first = sequence(270, 17);
    let second = sequence(270, 31);
    let other = sequence(60, 81);
    let mut reads = fixtures::paired_library(&first, 20);
    reads
        .seqs
        .extend(fixtures::paired_library(&second, 20).seqs);
    fixtures::add(&mut reads, &other, 200, 20);
    let seed = first[..150].to_vec();
    let mut contigs = vec![seed.clone(), second[..150].to_vec()];
    super::super::retain(&mut contigs, &reads, 3, None, 1).unwrap();
    assert_eq!(contigs[0], seed);
    assert_eq!(contigs[1], second);
    assert_eq!(contigs[2], other);
}

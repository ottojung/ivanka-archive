use super::*;

#[test]
fn exact_extension_is_strand_symmetric_and_rejects_errors() {
    let sequence = b"ACGTTGCAAGATCTGACTTAGCGGACTACATGCGTACCCGATTATGACTGGGCCATGCGTC";
    let read = &sequence[4..4 + K + 2];
    assert_eq!(link_locus(sequence, read, 0, 4), Some(4));
    let reverse = super::rc(read);
    assert_eq!(link_locus(sequence, &reverse, 0, 6), Some(4));
    let mut bad = read.to_vec();
    bad[K] = b'N';
    assert_eq!(link_locus(sequence, &bad, 0, 4), None);
    assert_eq!(link_locus(sequence, &read[..K], 0, 4), None);
}

#[test]
fn connected_breadth_is_not_scattered_breadth_squared() {
    assert_eq!(squared_breadth(&[3; 8], &[3; 6]), 64);
    assert_eq!(squared_breadth(&[3; 8], &[3, 3, 0, 0, 3, 3]), 32);
    assert_eq!(squared_breadth(&[3; 8], &[0; 6]), 8);
    assert_eq!(squared_breadth(&[3, 0, 3], &[3]), 4);
    assert_eq!(squared_breadth(&[], &[]), 0);
    assert_eq!(squared_breadth(&[3], &[]), 1);
}

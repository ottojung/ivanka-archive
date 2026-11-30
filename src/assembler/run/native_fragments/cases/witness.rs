use super::fixtures::{add, paired, rc};
use super::{reads, sequence};

#[test]
fn first_distinct_pair_remains_the_mate_witness() {
    let first = sequence(60, 2);
    let original = sequence(60, 17);
    let mut data = reads();
    data.seqs = paired(&first, &original, 100);
    data.seqs.extend(paired(&rc(&first), &rc(&original), 50));
    add(&mut data, &rc(&first), 100, 15);
    let (counts, total) = super::super::rank::counts(&data);
    let id = first.as_slice().min(rc(&first).as_slice()).to_vec();
    let (read, mate, n) = counts[id.as_slice()];
    assert_eq!(read, first.as_slice());
    assert_eq!(mate, original.as_slice());
    assert_eq!(n, 16);
    assert_eq!(total, 16);
}

use super::test_oracle::old;
use super::{build_index, rc, Reads, K};

fn reads(seqs: Vec<Vec<u8>>) -> Reads {
    let max_read_len = seqs.iter().map(Vec::len).max().unwrap_or(0);
    let index = build_index(&seqs);
    Reads {
        seqs,
        index,
        max_read_len,
        seed_counts: Default::default(),
        overhang_cache: Default::default(),
        overlength_rejections: Default::default(),
    }
}

#[test]
fn prefilter_preserves_order_with_variable_lengths_and_reverse_orientation() {
    // Each original read is followed by its reverse complement, as load does.
    let mut seqs = Vec::new();
    for read in [
        [vec![b'A'; K], vec![b'C'; 20]].concat(),
        [vec![b'A'; K], vec![b'G'; 15]].concat(),
        vec![b'T'; 50], // reverse complement is A^50, contributing an RC hit
    ] {
        seqs.push(read.clone());
        seqs.push(rc(&read));
    }
    let reads = reads(seqs);
    let contig = vec![b'A'; 120];
    let expected = old(&reads, &contig);
    assert_eq!(reads.overhangs_with_ids(&contig), expected);
    assert!(expected.1.contains(&2)); // reverse-complement anchor contributed
    assert!(expected.1.len() > 1);
}

#[test]
fn prefilter_handles_short_contig_and_max_read_len_beyond_contig() {
    let reads = reads(vec![vec![b'A'; K], vec![b'A'; K + 20]]);
    assert_eq!(reads.overhangs_with_ids(&[b'A'; K - 1]), (vec![], vec![]));
    let expected = old(&reads, &[b'A'; K]);
    assert_eq!(reads.overhangs_with_ids(&[b'A'; K]), expected);
}

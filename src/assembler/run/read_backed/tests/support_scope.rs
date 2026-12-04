use super::{index, scoring, Reads};

#[test]
fn alternative_path_count_does_not_change_local_read_support() {
    let seq = b"ACGTTGCAAGATCTGACTTAGCGGACTACATGCGTACCCGATTATGACTGGGCCATGCGTC";
    let mut reads = Reads {
        seqs: Vec::new(),
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len: seq.len(),
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    };
    for _ in 0..3 {
        reads
            .seqs
            .extend([seq.to_vec(), seq.to_vec(), seq.to_vec(), seq.to_vec()]);
    }
    let one = vec![seq.to_vec()];
    let solo = scoring::count(&one, &reads, &index::build(&one));
    assert!(solo.coverage[0] > 0);
    let mut many = vec![seq.to_vec(); 16];
    many.push(seq.repeat(10));
    let alternatives = scoring::count(&many, &reads, &index::build(&many));
    for i in 0..16 {
        assert_eq!(alternatives.coverage[i], solo.coverage[0]);
        assert_eq!(alternatives.pairs[i], solo.pairs[0]);
        assert_eq!(alternatives.depth[i], solo.depth[0]);
        assert_eq!(alternatives.coherent_pairs[i], solo.coherent_pairs[0]);
    }
    assert_eq!(alternatives.coverage[16], 0);
}

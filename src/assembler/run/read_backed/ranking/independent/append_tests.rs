use super::{
    append,
    identity_tests::{pair, rc, sequence},
    Reads, Statistics,
};

fn reads(contigs: &[Vec<u8>], alternate: usize) -> Reads {
    let mut seqs = Vec::new();
    for (i, count) in [45, alternate].into_iter().enumerate() {
        for pos in 0..count {
            let a = &contigs[i][pos..pos + 60];
            let b = rc(&contigs[i][pos + 150..pos + 210]);
            seqs.extend(pair(a, &b));
        }
    }
    Reads {
        seqs,
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len: 60,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    }
}

#[test]
fn append_separate_witnessed_path_without_changing_primary() {
    let contigs = vec![
        [sequence(713), sequence(22), sequence(23), sequence(24)].concat(),
        sequence(918),
    ];
    let stats = Statistics {
        depth: vec![],
        pairs: vec![45, 15],
        coverage: vec![2370, 570],
    };
    let first = ("primary".to_owned(), contigs[0].clone());
    let mut output = vec![first.clone()];
    append(&mut output, &contigs, &reads(&contigs, 15), &stats, 0);
    assert_eq!(output.len(), 2);
    assert_eq!(output[0], first);
    assert_eq!(output[1].1, contigs[1]);
    let mut output = vec![first.clone()];
    append(&mut output, &contigs, &reads(&contigs, 1), &stats, 0);
    assert_eq!(output, vec![first]);
}

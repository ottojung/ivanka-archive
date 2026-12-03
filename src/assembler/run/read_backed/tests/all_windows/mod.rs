use super::{index, rc, scoring, Reads, K};
mod oracle;

fn data(pairs: &[(Vec<u8>, Vec<u8>)]) -> Reads {
    Reads {
        seqs: pairs
            .iter()
            .flat_map(|(a, b)| [a.clone(), rc(a), b.clone(), rc(b)])
            .collect(),
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len: 100,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    }
}

#[test]
fn full_readback_matches_slow_strand_aware_window_oracle() {
    let a = oracle::sequence(250, 17);
    let b = oracle::sequence(155, 23);
    let contigs = vec![a.clone(), b.clone(), rc(&a[100..170]), vec![b'A'; 100]];
    let mut pairs = (0..60)
        .map(|i| (a[i..i + 61].to_vec(), b[i..i + 60].to_vec()))
        .collect::<Vec<_>>();
    pairs[0].0[11] = b'N';
    pairs[1].1 = vec![b'A'; 30];
    for reversed in [false, true] {
        let data = data(&pairs);
        let got = scoring::count(&contigs, &data, &index::build(&contigs));
        let want = oracle::count(&contigs, &pairs);
        assert_eq!(got.depth, want.depth);
        assert_eq!(got.pairs, want.pairs);
        assert_eq!(got.coverage, want.coverage);
        if !reversed {
            pairs.iter_mut().for_each(|(a, b)| {
                *a = rc(a);
                *b = rc(b);
            });
        }
    }
}

#[test]
fn odd_position_windows_are_no_longer_invisible() {
    let a = oracle::sequence(2 * K + 10, 39);
    let pair = (a.clone(), vec![b'N'; K]);
    let contigs = vec![a.clone()];
    let reads = data(&[pair.clone(), pair.clone(), pair]);
    let got = scoring::count(&contigs, &reads, &index::build(&contigs));
    assert_eq!(got.depth[0], vec![3; a.len() - K + 1]);
    assert_eq!(got.pairs, vec![3]);
}

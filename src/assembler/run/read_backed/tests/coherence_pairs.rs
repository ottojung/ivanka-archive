use super::{index, rc, scoring, Reads};

fn fixture(a: &[u8], b: &[u8]) -> Reads {
    Reads {
        seqs: (0..3)
            .flat_map(|_| [a.to_vec(), rc(a), b.to_vec(), rc(b)])
            .collect(),
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len: a.len().max(b.len()),
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    }
}

#[test]
fn exact_inward_pairs_count_once_and_not_by_alternative_path_count() {
    let mut state = 17u64;
    let seq = (0..300)
        .map(|_| {
            state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
            b"ACGT"[(state >> 62) as usize]
        })
        .collect::<Vec<_>>();
    let a = &seq[20..120];
    let b = rc(&seq[150..250]);
    let reads = fixture(a, &b);
    let contigs = vec![seq.clone(); 16];
    let stats = scoring::count(&contigs, &reads, &index::build(&contigs));
    assert_eq!(stats.pairs, vec![3; 16]);
    assert_eq!(stats.coherent_pairs, vec![3; 16]);
    let swapped = fixture(&b, a);
    let swapped_stats = scoring::count(&contigs, &swapped, &index::build(&contigs));
    assert_eq!(stats.coherent_pairs, swapped_stats.coherent_pairs);
    let same_strand = fixture(a, &seq[150..250]);
    let same_stats = scoring::count(&contigs, &same_strand, &index::build(&contigs));
    assert_eq!(same_stats.pairs, stats.pairs);
    assert_eq!(same_stats.coverage, stats.coverage);
    assert_eq!(same_stats.coherent_pairs, vec![0; 16]);
}

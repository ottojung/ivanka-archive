use super::{fresh, index, scoring, Reads};
use std::collections::HashMap;

fn pseudo(seed: u64, len: usize) -> Vec<u8> {
    let mut value = seed;
    (0..len)
        .map(|_| {
            value = value.wrapping_mul(6364136223846793005).wrapping_add(1);
            [b'A', b'C', b'G', b'T'][(value >> 33) as usize & 3]
        })
        .collect()
}

#[test]
fn reused_locus_table_matches_fresh_allocation() {
    let contigs = vec![pseudo(7, 400), pseudo(11, 400)];
    let hits = index::build(&contigs);
    let seqs = vec![
        contigs[0][..120].to_vec(),
        contigs[0][..120].to_vec(),
        contigs[1][180..300].to_vec(),
        contigs[1][180..300].to_vec(),
    ];
    let reads = Reads {
        seqs,
        index: HashMap::new(),
        seed_counts: HashMap::new(),
        max_read_len: 120,
        overhang_cache: Default::default(),
        overlength_rejections: Default::default(),
    };
    let actual = scoring::count(&contigs, &reads, &hits);
    let expected = fresh(&contigs, &reads, &hits);
    assert_eq!(actual.pairs, expected.pairs);
    assert_eq!(actual.coverage, expected.coverage);
    assert_eq!(actual.depth, expected.depth);
}

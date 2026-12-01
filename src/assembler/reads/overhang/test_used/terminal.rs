use super::{encode, Reads, K};

#[test]
fn terminal_index_dedup_preserves_repetitive_high_depth_overhangs() {
    let mut seqs = Vec::with_capacity(40_000);
    for _ in 0..20_000 {
        seqs.push(vec![b'A'; 43]);
        seqs.push(vec![b'T'; 43]);
    }
    let index = super::super::build_index(&seqs);
    let anchor = encode(&[b'A'; K]).unwrap();
    assert_eq!(index.get(&anchor).unwrap().len(), 40_000);
    let reads = Reads {
        quals: seqs.iter().map(|s| vec![b'I'; s.len()]).collect(),
        seqs,
        index,
        max_read_len: 43,
        seed_counts: Default::default(),
        overhang_cache: Default::default(),
        overlength_rejections: Default::default(),
    };
    let (overhangs, ids) = reads.overhangs_with_ids(&[b'A'; K]);
    assert_eq!(ids.len(), 20_000);
    assert!(overhangs.iter().all(|suffix| suffix == &vec![b'A'; 12]));
}

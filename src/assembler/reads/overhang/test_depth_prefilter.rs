use super::{build_index, encode, Reads, K};

#[test]
fn depth_prefilter_preserves_exact_overhangs_and_skips_impossible_anchors() {
    // 1200 reads with the anchor k-mer at many sampled positions: a high-depth
    // posting list like the retained ultradeep runtime cases.
    let mut seqs = Vec::new();
    for length in [100usize, 250, 300] {
        for _ in 0..400 {
            seqs.push(vec![b'A'; length]);
        }
    }
    let index = build_index(&seqs);
    let anchor = encode(&[b'A'; K]).unwrap();
    let total = index[&anchor].len();
    assert_eq!(total, 20_400);
    let reads = Reads {
        seqs,
        index,
        max_read_len: 300,
        seed_counts: Default::default(),
        overhang_cache: Default::default(),
        overlength_rejections: Default::default(),
    };
    let contig = vec![b'A'; 300];
    let (ext, ids) = reads.overhangs_with_ids(&contig);
    // One suffix per original read, in the order the anchor queries reach
    // each read length (300-nt reads first, then 250-nt, then 100-nt).
    let expected: Vec<u32> = (400..600).chain(200..400).chain(0..200).collect();
    assert_eq!(ids, expected);
    assert_eq!(ext, vec![vec![b'A']; 600]);

    // At the first scanned query only anchor position 0 can leave a suffix.
    let q = contig.len() - (reads.max_read_len - 1);
    let limit = reads.max_read_len.saturating_sub(contig.len() - q);
    let surviving = reads.index[&anchor]
        .iter()
        .filter(|hit| (hit.pos as usize) < limit)
        .count();
    assert_eq!(surviving, 1_200); // 94.1% of first-query postings are impossible
}

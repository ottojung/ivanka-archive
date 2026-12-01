use super::{evidence, Reads};

pub(super) fn rc(seq: &[u8]) -> Vec<u8> {
    seq.iter()
        .rev()
        .map(|b| match b {
            b'A' => b'T',
            b'T' => b'A',
            b'C' => b'G',
            _ => b'C',
        })
        .collect()
}
pub(super) fn sequence(mut x: u64) -> Vec<u8> {
    (0..600)
        .map(|_| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            b"ACGT"[(x & 3) as usize]
        })
        .collect()
}
pub(super) fn pair(a: &[u8], b: &[u8]) -> [Vec<u8>; 4] {
    [a.to_vec(), rc(a), b.to_vec(), rc(b)]
}
#[test]
fn duplicates_and_mate_swaps_are_one_original_sequence_pair() {
    let contigs = vec![sequence(713), sequence(918)];
    let a = &contigs[0][10..70];
    let b = rc(&contigs[0][150..210]);
    let c = &contigs[1][20..80];
    let d = rc(&contigs[1][160..220]);
    let mut seqs = Vec::new();
    for _ in 0..25 {
        seqs.extend(pair(a, &b));
        seqs.extend(pair(&b, a));
        seqs.extend(pair(c, &d));
    }
    let reads = Reads {
        seqs,
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len: 60,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    };
    let mut masks = evidence::masks(&contigs, &reads, &[true, true], None);
    masks.sort_unstable();
    assert_eq!(masks, vec![1, 2]);
}

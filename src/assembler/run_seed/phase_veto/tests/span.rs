use super::syn::rc;
use super::{highq, reject_unsupported_recombinants};

// Two loci observed by real pairs only as GG or TT. The candidate contig is
// GT, a combination no original pair supports. `gap` decides whether a pair
// can physically bridge both loci: past the span bound, phase is genuinely
// unidentifiable and must not be asserted as contradicted.
fn two_locus(gap: usize) -> (Vec<u8>, Vec<Vec<u8>>) {
    let (p1, p2) = (200usize, 200usize + gap);
    let mut seed = 13u64;
    let gg = (0..p2 + 130)
        .map(|_| {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            b"ACGT"[(seed & 3) as usize]
        })
        .collect::<Vec<u8>>();
    let mut gt = gg.clone();
    gt[p1] = b'G';
    gt[p2] = b'T';
    let mut tt = gg.clone();
    tt[p1] = b'T';
    tt[p2] = b'T';
    let mut reads = Vec::new();
    for i in 0..30 {
        let hap = if i % 2 == 0 { &gg } else { &tt };
        let r1 = hap[p1 - 60 + i % 5..p1 + 40 + i % 5].to_vec();
        let r2 = rc(&hap[p2 - 40 + i % 5..p2 + 60 + i % 5]);
        reads.extend([r1.clone(), rc(&r1), r2.clone(), rc(&r2)]);
    }
    (gt, reads)
}

#[test]
fn spanning_pairs_withhold_recombinant() {
    let (gt, reads) = two_locus(200);
    let quals = highq(&reads);
    let (s, _) = reject_unsupported_recombinants(vec![gt], vec![1], &reads, &quals, 0);
    assert!(s.is_empty());
}

#[test]
fn beyond_span_keeps_unidentifiable_phase() {
    let (gt, reads) = two_locus(500);
    let quals = highq(&reads);
    let (s, _) = reject_unsupported_recombinants(vec![gt.clone()], vec![1], &reads, &quals, 0);
    assert_eq!(s, vec![gt]);
}

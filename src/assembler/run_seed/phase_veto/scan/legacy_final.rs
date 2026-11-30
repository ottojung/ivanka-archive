// Final dense-matrix decision for the frozen pre-band reference.
pub(super) fn decide(ref_seen: &[bool], counts: &[u8], nv: usize) -> bool {
    for i in 0..nv {
        for j in i + 1..nv {
            let k = i * nv + j;
            if !ref_seen[k] && counts[k] >= 8 {
                return true;
            }
        }
    }
    false
}

pub(crate) fn eager_observations(
    seq: &[u8],
    reads: &[Vec<u8>],
    quals: &[Vec<u8>],
) -> Vec<Vec<(usize, u8)>> {
    let index = super::super::evidence::uniq_flanks(seq);
    let preps = super::super::evidence::make_preps(reads, quals);
    reads
        .chunks_exact(4)
        .zip(preps.chunks_exact(4))
        .map(|(pr, pp)| {
            super::merge::pair_calls(
                [&pr[0], &pr[1], &pr[2], &pr[3]],
                [&pp[0], &pp[1], &pp[2], &pp[3]],
                &index,
            )
        })
        .collect()
}

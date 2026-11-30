mod band;
mod calls;
#[cfg(test)]
mod controls;
#[cfg(test)]
mod equivalence;
#[cfg(test)]
mod legacy;
#[cfg(test)]
mod legacy_final;
mod merge;
mod pairscan;
mod record;

pub(super) use super::evidence::{validw, FlankIndex, Prep, A, INV, K128};
pub(super) use pairscan::unsupported_pair;

// Stream one original pair at a time. Keep only its four oriented
// preparations and calls, never the library-sized call or k-mer arrays.
pub(super) fn observations<'a>(
    seq: &[u8],
    reads: &'a [Vec<u8>],
    quals: &'a [Vec<u8>],
) -> impl Iterator<Item = Vec<(usize, u8)>> + 'a {
    let index = super::evidence::uniq_flanks(seq);
    reads
        .chunks_exact(4)
        .zip(quals.chunks_exact(4))
        .map(move |(pr, q)| {
            let pp = super::evidence::make_preps(pr, q);
            merge::pair_calls(
                [&pr[0], &pr[1], &pr[2], &pr[3]],
                [&pp[0], &pp[1], &pp[2], &pp[3]],
                &index,
            )
        })
}

#[cfg(test)]
pub(super) use legacy_final::eager_observations;

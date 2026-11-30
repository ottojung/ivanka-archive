mod additive;
#[cfg(test)]
mod cases;
mod rank;
mod represent;
mod select;
mod support;
#[cfg(test)]
mod tests;

pub(super) use super::{fasta_seeds, rolling_canonical_kmers, Reads};
pub(crate) use select::retain;

/// No extension or index lookup remains on the seeded output path.
pub(super) fn retain_seeded(
    contigs: &mut Vec<Vec<u8>>,
    reads: &mut Reads,
    limit: usize,
    supplied: Option<&str>,
) -> std::io::Result<usize> {
    reads.index = Default::default();
    *reads.overhang_cache.get_mut() = Default::default();
    retain(contigs, reads, limit, supplied)
}

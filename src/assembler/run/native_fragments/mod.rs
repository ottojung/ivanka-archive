mod additive;
#[cfg(test)]
mod cases;
mod consolidate;
mod rank;
mod represent;
mod select;
mod support;
#[cfg(test)]
mod tests;
#[cfg(test)]
use tests::{reads, sequence};

pub(super) use super::{fasta_seeds, rc, rolling_canonical_kmers, Reads};
pub(crate) use select::retain;
/// Preserve the existing seeded-only activation of native fragment recovery.
pub(super) fn retain_seeded(
    contigs: &mut Vec<Vec<u8>>,
    reads: &Reads,
    limit: usize,
    supplied: Option<&str>,
    protected: usize,
) -> std::io::Result<()> {
    if supplied.is_some() {
        retain(contigs, reads, limit, supplied, protected)?;
    }
    Ok(())
}

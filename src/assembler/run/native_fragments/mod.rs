mod additive;
#[cfg(test)]
mod cases;
mod extension;
mod rank;
mod recycle;
mod represent;
mod select;
mod support;
#[cfg(test)]
mod tests;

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
    if let Some(path) = supplied {
        retain(contigs, reads, limit, supplied, protected)?;
        if contigs.len() == limit && !reads.seqs.is_empty() {
            let omitted = super::seed_duplicates::omitted(contigs, path)?;
            recycle::refill::verified(contigs, reads, path, omitted)?;
        }
    }
    Ok(())
}

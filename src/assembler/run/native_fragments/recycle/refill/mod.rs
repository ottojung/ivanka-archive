//! Reclaim only output capacity already freed by exact caller-seed omission.
use super::{additive, extension, represent, support, Reads};
use std::collections::HashSet;
use std::io;

/// Existing output sequences and their order are unchanged. Each additional
/// fragment has a complete original observation and locally supported keys.
pub(in super::super) fn verified(
    contigs: &mut Vec<Vec<u8>>,
    reads: &Reads,
    supplied: &str,
    omitted: usize,
) -> io::Result<()> {
    if omitted == 0 {
        return Ok(());
    }
    let limit = contigs.len().saturating_add(omitted);
    let mut covered = HashSet::new();
    represent::covered(&mut covered, contigs, Some(supplied))?;
    let ranked = support::ranked(reads);
    let eligible = extension::evidence::eligible_for(&ranked, reads, |seq| {
        represent::novel_count(&covered, seq) > 0
    });
    let added = additive::fill(contigs, &mut covered, &eligible, limit);
    eprintln!("IVANKA_NATIVE_SEED_OMISSION_REFILL omitted={omitted} added={added}");
    Ok(())
}

#[cfg(test)]
mod tests;
#[cfg(test)]
use super::{rc, reads, sequence};

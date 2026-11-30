use super::{canonical_kmer, write_snv_audit};
use std::collections::HashMap;
use std::io;

// Preserve the optional evidence-only audit independently of FASTA output.
pub(super) fn write(
    path: Option<&str>,
    audit: &[(Vec<u8>, usize)],
    contigs: &[Vec<u8>],
    counts: &HashMap<u64, u32>,
) -> io::Result<()> {
    if let Some(path) = path {
        let count = write_snv_audit(path, audit, contigs, counts, canonical_kmer)?;
        eprintln!(
            "Ivanka separately observed {} unphased SNV alternatives",
            count
        );
    }
    Ok(())
}

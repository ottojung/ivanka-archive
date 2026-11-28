use super::{circle, island, tiling, Entry, Reads, K};
use std::fs::File;
use std::io::{self, BufWriter, Write};

/// One complete FASTA replacement; no partially ranked output is exposed.
pub(super) fn emit(path: &str, entries: &[Entry]) -> io::Result<()> {
    let mut output = BufWriter::new(File::create(path)?);
    for (header, sequence) in entries {
        output.write_all(header.as_bytes())?;
        output.write_all(b"\n")?;
        output.write_all(sequence)?;
        output.write_all(b"\n")?;
    }
    output.flush()
}

/// Render one path from statistics computed only from its own contig group.
/// Keeping groups separate prevents additive paths from changing the anchor's
/// 31-mer placement, read-pair attribution, island bounds or tiling.
pub(super) fn render(sequence: &[u8], depth: &[u32], reads: &Reads, header: &str) -> Vec<Entry> {
    let repaired = circle::repair(sequence, depth, reads);
    let (seq, dep): (&[u8], &[u32]) = match &repaired {
        Some((s, d)) => (s, d),
        None => (sequence, depth),
    };
    if repaired.is_some() {
        eprintln!("IVANKA_READ_BACKED_REOPENED_CYCLE len={}", seq.len());
    }
    let (start, end) = island::bounds(seq, dep);
    let observed = &dep[start..end.saturating_sub(K - 1).max(start)];
    tiling::partition(
        &format!("{header} len={}", seq.len()),
        &seq[start..end],
        observed,
    )
}

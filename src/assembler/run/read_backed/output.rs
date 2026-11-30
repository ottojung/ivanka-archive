use super::{circle, ranking, scoring::Statistics, tiling, trimming, Entry, Reads};
use std::fs::File;
use std::io::{self, BufWriter, Write};

/// One complete FASTA replacement; no partially ranked output is exposed.
pub(super) fn write(path: &str, entries: &[Entry]) -> io::Result<()> {
    let mut output = BufWriter::new(File::create(path)?);
    for (header, sequence) in entries {
        output.write_all(header.as_bytes())?;
        output.write_all(b"\n")?;
        output.write_all(sequence)?;
        output.write_all(b"\n")?;
    }
    output.flush()
}

// A component with a read-unsubstantiated internal join contributes both
// flanks instead of one bridge. Every rendered piece is a subsequence of the
// native contig; no base is invented, reordered or reoriented across the gap.
pub(super) fn component(
    contigs: &[Vec<u8>],
    reads: &Reads,
    statistics: &Statistics,
    chosen: usize,
) -> Vec<Entry> {
    let joined = ranking::junction(&statistics.depth[chosen], &statistics.spans[chosen]);
    let native = &contigs[chosen];
    let repaired =
        circle::repair_or_native(native, &statistics.depth[chosen], reads, joined.is_some());
    let (sequence, depth): (&[u8], &[u32]) = repaired.as_ref().map_or(
        (native.as_slice(), statistics.depth[chosen].as_slice()),
        |(s, d)| (s.as_slice(), d.as_slice()),
    );
    let trim = circle::terminal_prefix_trim(sequence, reads);
    let (sequence, depth) = trimming::terminal_prefix(sequence, depth, trim);
    ranking::pieces(joined, sequence.len() + trim)
        .into_iter()
        .enumerate()
        .flat_map(|(index, (from, to))| {
            let (from, to) = (
                from.saturating_sub(trim),
                to.saturating_sub(trim).min(sequence.len()),
            );
            if from >= to {
                return Vec::new();
            }
            let name = format!(">ivanka_{} len={}", chosen + 1, to - from);
            let name = if index == 0 {
                name
            } else {
                format!("{name}_flank{}", index + 1)
            };
            tiling::present(sequence, depth, (from, to), &name)
        })
        .collect()
}

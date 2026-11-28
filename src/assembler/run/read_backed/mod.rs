//! Original-pair evidence selects a defensible dominant contig without references.
mod circle;
mod index;
mod island;
mod output;
mod ranking;
mod scoring;
#[cfg(test)]
mod tests;
mod tiling;
mod trimming;

use super::{encode, Reads, K};
use std::fs;
use std::io::{self, Write};

type Entry = (String, Vec<u8>);

/// One complete FASTA replacement; no partially ranked output is exposed.
fn write_fasta(path: &str, entries: &[Entry]) -> io::Result<()> {
    let mut output = io::BufWriter::new(fs::File::create(path)?);
    for (header, sequence) in entries {
        output.write_all(header.as_bytes())?;
        output.write_all(b"\n")?;
        output.write_all(sequence)?;
        output.write_all(b"\n")?;
    }
    output.flush()
}

fn selection(native: usize, chosen: usize, stats: &scoring::Statistics) {
    eprintln!("IVANKA_READ_BACKED_SELECTION native {native} selected [{chosen}] covered_31mers [{}] supporting_pairs [{}] read_support_products [{}]", stats.coverage[chosen], stats.pairs[chosen], stats.coverage[chosen] * stats.pairs[chosen]);
}

pub(super) fn write(path: &str, contigs: &[Vec<u8>], reads: &Reads) -> io::Result<usize> {
    if contigs.is_empty() {
        return write_fasta(path, &[]).map(|()| 0);
    }
    let hits = index::build(contigs);
    let statistics = scoring::count(contigs, reads, &hits);
    let chosen = ranking::best(contigs, &statistics);
    if let Some((per_mille, first, repeat)) = index::uniqueness::repeated_path(&contigs[chosen]) {
        eprintln!(
            "IVANKA_READ_BACKED_REPEATED_PATH per_mille={} windows=[{}:{}]",
            per_mille, first, repeat
        );
    }
    selection(contigs.len(), chosen, &statistics);
    let mut selected = output::component(contigs, reads, &statistics, chosen);
    for candidate in ranking::additional(contigs, &statistics, chosen) {
        selection(contigs.len(), candidate, &statistics);
        selected.extend(output::component(contigs, reads, &statistics, candidate));
    }
    write_fasta(path, &selected)?;
    Ok(selected.len())
}

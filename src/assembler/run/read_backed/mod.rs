//! Original-pair evidence selects a defensible dominant contig without references.
mod circle;
pub(crate) use circle::{detect, period, windows};
mod index;
mod island;
mod output;
mod ranking;
mod scoring;
#[cfg(test)]
mod tests;
mod tiling;
mod trimming;

use super::{encode, rolling_canonical_kmers, Reads, EXCLUSIVE_EVIDENCE_FLOOR, K};
use std::io;

type Entry = (String, Vec<u8>);

pub(super) fn write(
    path: &str,
    contigs: &[Vec<u8>],
    reads: &Reads,
    anchor: usize,
) -> io::Result<usize> {
    let selected = entries(contigs, reads, anchor);
    output::emit(path, &selected)?;
    Ok(selected.len())
}

/// The base anchor is scored and clipped in the exact base contig set; additive
/// paths are rendered afterwards as separate entries. A shared 31-mer pushed
/// past the placement cap, or an added read pair, can therefore never re-score
/// or re-clip the anchor and drop read-supported bases from the final FASTA.
fn entries(contigs: &[Vec<u8>], reads: &Reads, anchor: usize) -> Vec<Entry> {
    if contigs.is_empty() {
        return Vec::new();
    }
    let anchor = anchor.min(contigs.len());
    let base = &contigs[..anchor];
    let hits = index::build(base);
    let stats = scoring::count(base, reads, &hits);
    let chosen = ranking::best(base, &stats);
    let header = format!(">ivanka_{}", chosen + 1);
    let mut selected = output::render(&base[chosen], &stats.depth[chosen], reads, &header);
    let prior = ranking::monotone_best(contigs, chosen, reads);
    eprintln!(
        "IVANKA_READ_BACKED_SELECTION native {} selected [{}] covered_31mers [{}] supporting_pairs [{}] read_support_products [{}] IVANKA_FINAL_MONOTONE prior_winner=[{}]",
        base.len(), chosen, stats.coverage[chosen], stats.pairs[chosen], stats.coverage[chosen] * stats.pairs[chosen], prior);

    for (offset, seq) in contigs[anchor..].iter().enumerate() {
        let group = std::slice::from_ref(seq);
        let extra_hits = index::build(group);
        let extra = scoring::count(group, reads, &extra_hits);
        let header = format!(">ivanka_private_{}", offset + 1);
        selected.extend(output::render(seq, &extra.depth[0], reads, &header));
    }
    circle::period::emit(&mut selected, reads);
    selected
}

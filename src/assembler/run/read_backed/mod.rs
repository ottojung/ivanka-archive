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

use super::{encode, rc, Reads, K};
use std::io;

type Entry = (String, Vec<u8>);

pub(super) fn write(path: &str, contigs: &[Vec<u8>], reads: &Reads) -> io::Result<usize> {
    if contigs.is_empty() {
        return output::write(path, &[]).map(|()| 0);
    }
    let hits = index::build(contigs);
    let statistics = scoring::count(contigs, reads, &hits);
    let chosen = ranking::best_with_pairs(contigs, reads, &statistics);
    let mut selected = output::select(chosen, &contigs[chosen], &statistics.depth[chosen], reads);
    ranking::append_independent(&mut selected, contigs, reads, &statistics, chosen);
    output::report(contigs.len(), chosen, &statistics);
    output::write(path, &selected)?;
    Ok(selected.len())
}

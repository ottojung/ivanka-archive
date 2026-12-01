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
use std::io;

type Entry = (String, Vec<u8>);

fn selection(native: usize, chosen: usize, stats: &scoring::Statistics) {
    eprintln!("IVANKA_READ_BACKED_SELECTION native {native} selected [{chosen}] covered_31mers [{}] supporting_pairs [{}] read_support_products [{}]", stats.coverage[chosen], stats.pairs[chosen], stats.coverage[chosen] * stats.pairs[chosen]);
}

pub(super) fn write(path: &str, contigs: &[Vec<u8>], reads: &Reads) -> io::Result<usize> {
    if contigs.is_empty() {
        return output::write(path, &[]).map(|()| 0);
    }
    let hits = index::build(contigs);
    let statistics = scoring::count(contigs, reads, &hits);
    let chosen = ranking::best(contigs, &statistics);
    let mut choices = vec![chosen];
    choices.extend(ranking::additional(contigs, &statistics, chosen));
    if let Some(improved) = ranking::exact_pairs::improve(contigs, reads, &statistics, &choices) {
        choices = improved;
    }
    let mut selected = Vec::new();
    for candidate in choices {
        selection(contigs.len(), candidate, &statistics);
        selected.extend(output::component(contigs, reads, &statistics, candidate));
    }
    output::write(path, &selected)?;
    Ok(selected.len())
}

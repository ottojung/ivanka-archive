mod continuity;
mod scan;

#[cfg(test)]
use super::rc;
use super::{index::Hits, Reads, K};

pub(super) struct Statistics {
    pub(super) depth: Vec<Vec<u32>>,
    pub(super) pairs: Vec<usize>,
    pub(super) coverage: Vec<usize>,
    pub(super) linked_breadth: Vec<u128>,
}

/// Count each original pair once per path and per supported local link.
pub(super) fn count(contigs: &[Vec<u8>], reads: &Reads, hits: &Hits) -> Statistics {
    let mut depth = scan::zero_counts(contigs, K);
    let mut links = scan::zero_counts(contigs, K + 2);
    let mut pairs = vec![0usize; contigs.len()];
    for oriented in reads.seqs.chunks_exact(4).take(80_000) {
        for (candidate, support) in scan::pair(contigs, oriented, hits) {
            if support.loci.len() < 2 {
                continue;
            }
            pairs[candidate] += 1;
            for locus in support.loci {
                depth[candidate][locus] += 1;
            }
            for locus in support.links {
                links[candidate][locus] += 1;
            }
        }
    }
    let coverage = depth
        .iter()
        .map(|d| d.iter().filter(|&&v| v >= 3).count())
        .collect();
    let linked_breadth = depth
        .iter()
        .zip(&links)
        .map(|(d, l)| continuity::squared_breadth(d, l))
        .collect();
    Statistics {
        depth,
        pairs,
        coverage,
        linked_breadth,
    }
}

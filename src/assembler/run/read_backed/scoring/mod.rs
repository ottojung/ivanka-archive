mod anchor;
mod geometry;
mod scan;

use super::{index::Hits, Reads, K};

pub(super) struct Statistics {
    pub(super) depth: Vec<Vec<u32>>,
    pub(super) pairs: Vec<usize>,
    pub(super) coverage: Vec<usize>,
    pub(super) coherent_pairs: Vec<usize>,
}

/// Preserve original depth and pair counts; measure coherent pairs separately.
pub(super) fn count(contigs: &[Vec<u8>], reads: &Reads, hits: &Hits) -> Statistics {
    let mut depth = contigs
        .iter()
        .map(|seq| vec![0; seq.len().saturating_sub(K - 1)])
        .collect::<Vec<_>>();
    let mut pairs = vec![0usize; contigs.len()];
    let mut coherent_pairs = pairs.clone();
    for oriented in reads.seqs.chunks_exact(4).take(80_000) {
        let mates = [&oriented[0][..], &oriented[2][..]];
        for (candidate, support) in scan::pair(contigs, mates, hits) {
            if support.loci.len() < 2 {
                continue;
            }
            pairs[candidate] += 1;
            coherent_pairs[candidate] += usize::from(geometry::coherent(
                &support.anchors,
                mates.map(<[u8]>::len),
                contigs[candidate].len(),
            ));
            for locus in support.loci {
                depth[candidate][locus] += 1;
            }
        }
    }
    let coverage = depth
        .iter()
        .map(|d| d.iter().filter(|&&v| v >= 3).count())
        .collect();
    Statistics {
        depth,
        pairs,
        coverage,
        coherent_pairs,
    }
}

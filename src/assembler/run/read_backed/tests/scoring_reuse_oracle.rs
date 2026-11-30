use super::{index, scoring, Reads, K};
use std::collections::{HashMap, HashSet};

// Fresh-map oracle: the old allocation pattern, independent of the reuse path.
pub fn fresh(contigs: &[Vec<u8>], reads: &Reads, hits: &index::Hits) -> scoring::Statistics {
    let mut depth = contigs
        .iter()
        .map(|s| vec![0u32; s.len() - (K - 1)])
        .collect::<Vec<_>>();
    let mut pairs = vec![0usize; contigs.len()];
    for group in reads.seqs.chunks_exact(4).take(80_000) {
        let mut matched = HashMap::<usize, HashSet<usize>>::new();
        for read in [&group[0], &group[2]] {
            for pos in (0..=read.len() - K).step_by(2) {
                if let Some(locations) = hits.get(&read[pos..pos + K]) {
                    for &(candidate, locus) in locations {
                        matched.entry(candidate).or_default().insert(locus);
                    }
                }
            }
        }
        for (candidate, loci) in matched {
            if loci.len() >= 2 {
                pairs[candidate] += 1;
                for locus in loci {
                    depth[candidate][locus] += 1;
                }
            }
        }
    }
    let coverage = depth
        .iter()
        .map(|d| d.iter().filter(|&&v| v >= 3).count())
        .collect();
    scoring::Statistics {
        depth,
        pairs,
        coverage,
    }
}

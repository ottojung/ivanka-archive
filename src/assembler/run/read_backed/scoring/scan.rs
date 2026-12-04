use super::{continuity, Hits, K};
use std::collections::{HashMap, HashSet};

#[derive(Default)]
pub(super) struct Support {
    pub(super) loci: HashSet<usize>,
    pub(super) links: HashSet<usize>,
}

pub(super) fn pair(
    contigs: &[Vec<u8>],
    oriented: &[Vec<u8>],
    hits: &Hits,
) -> HashMap<usize, Support> {
    let mut matched = HashMap::<usize, Support>::new();
    for read in [&oriented[0], &oriented[2]] {
        if read.len() < K {
            continue;
        }
        for pos in (0..=read.len() - K).step_by(2) {
            if let Some(locations) = hits.get(&read[pos..pos + K]) {
                for &(candidate, locus) in locations {
                    let support = matched.entry(candidate).or_default();
                    support.loci.insert(locus);
                    if let Some(start) =
                        continuity::link_locus(&contigs[candidate], read, pos, locus)
                    {
                        support.links.insert(start);
                    }
                }
            }
        }
    }
    matched
}

pub(super) fn zero_counts(contigs: &[Vec<u8>], width: usize) -> Vec<Vec<u32>> {
    contigs
        .iter()
        .map(|seq| vec![0; seq.len().saturating_sub(width - 1)])
        .collect()
}

use super::{anchor::Anchors, Hits, K};
use std::collections::{HashMap, HashSet};

#[derive(Default)]
pub(super) struct Support {
    pub(super) loci: HashSet<usize>,
    pub(super) anchors: [Anchors; 2],
}

pub(super) fn pair(contigs: &[Vec<u8>], mates: [&[u8]; 2], hits: &Hits) -> HashMap<usize, Support> {
    let mut matched = HashMap::<usize, Support>::new();
    for (mate, read) in mates.into_iter().enumerate() {
        if read.len() < K {
            continue;
        }
        for pos in (0..=read.len() - K).step_by(2) {
            if let Some(locations) = hits.get(&read[pos..pos + K]) {
                for group in locations.chunk_by(|a, b| a.0 == b.0) {
                    let (candidate, locus) = group[0];
                    let support = matched.entry(candidate).or_default();
                    support.loci.extend(group.iter().map(|&(_, p)| p));
                    if group.len() == 1 {
                        support.anchors[mate].add(&contigs[candidate], read, pos, locus);
                    }
                }
            }
        }
    }
    matched
}

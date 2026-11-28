use super::{HashMap, HashSet, Hits, K};

/// Loci per candidate supported by one original pair: all hits, then the
/// subset whose oriented 31-mer occurs in no other candidate.
///
/// Both mates are scanned in their given orientation. The index already
/// carries both strands of every contig, so a hit is read-derived evidence
/// only: no truth, reference panel or evaluator output reaches this path.
/// The original pair remains the voting unit, which keeps provenance intact
/// and makes selection depend solely on deterministic read evidence.
pub(super) type Loci = (
    HashMap<usize, HashSet<usize>>,
    HashMap<usize, HashSet<usize>>,
);

pub(super) fn pair_loci(hits: &Hits, first: &[u8], second: &[u8]) -> (Loci, u16) {
    let mut matched: HashMap<usize, HashSet<usize>> = HashMap::new();
    let mut exclusive: HashMap<usize, HashSet<usize>> = HashMap::new();
    let mut ambiguous = 0u16;
    for read in [first, second] {
        if read.len() < K {
            continue;
        }
        let mut extents = [(usize::MAX, 0usize); 16];
        for pos in (0..=read.len() - K).step_by(2) {
            if let Some(locations) = hits.get(&read[pos..pos + K]) {
                for &(candidate, locus) in locations {
                    matched.entry(candidate).or_default().insert(locus);
                    let (lo, hi) = &mut extents[candidate];
                    *lo = (*lo).min(locus);
                    *hi = (*hi).max(locus);
                    if locations.iter().all(|&(other, _)| other == candidate) {
                        exclusive.entry(candidate).or_default().insert(locus);
                    }
                }
            }
        }
        // A single mate cannot cover two 31-mer starts farther apart
        // than its own length permits. Keep the locus evidence, but do not
        // turn incompatible placements into a vote spanning a junction.
        for (candidate, (lo, hi)) in extents.into_iter().enumerate() {
            if lo != usize::MAX && hi - lo > read.len() - K {
                ambiguous |= 1 << candidate;
            }
        }
    }
    ((matched, exclusive), ambiguous)
}

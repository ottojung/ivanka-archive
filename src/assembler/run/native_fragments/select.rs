use super::{additive, extension, represent, support, Reads};
use std::collections::HashSet;
use std::io;

/// Fill unused native contig slots with intact read-derived fragments.
/// Rank disjoint observations by distinct breadth, then support. The additive
/// pass uses only remaining slots. Non-seed contigs can be extended by an
/// intact observation containing their entire previous sequence.
pub(crate) fn retain(
    contigs: &mut Vec<Vec<u8>>,
    reads: &Reads,
    limit: usize,
    supplied: Option<&str>,
    protected: usize,
) -> io::Result<usize> {
    if contigs.len() >= limit {
        return Ok(0);
    }
    let mut represented = HashSet::new();
    represent::covered(&mut represented, contigs, supplied)?;
    let first = protected.min(contigs.len());
    let mut added = 0;
    let candidates = support::ranked(reads);
    let mut disjoint = candidates.iter().collect::<Vec<_>>();
    disjoint.sort_by_cached_key(|(seq, support)| {
        (
            std::cmp::Reverse(represent::novel_count(&represented, seq)),
            std::cmp::Reverse(*support),
        )
    });
    for (seq, observed_pairs) in disjoint {
        if contigs.len() >= limit {
            break;
        }
        if !represent::uncovered(&represented, seq) {
            continue;
        }
        eprintln!(
            "IVANKA_NATIVE_FRAGMENT_RETAINED len={} observed_pairs={} source=original_pair_sequence",
            seq.len(), observed_pairs
        );
        represent::cover(&mut represented, seq);
        contigs.push(seq.clone());
        added += 1;
    }
    added += additive::fill(contigs, &mut represented, &candidates, limit);
    extension::verified(&mut contigs[first..], &mut represented, &candidates, reads);
    eprintln!(
        "IVANKA_NATIVE_FRAGMENT_TOTAL added={} limit={}",
        added, limit
    );
    Ok(added)
}

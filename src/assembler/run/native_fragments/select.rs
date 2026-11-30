use super::{additive, represent, support, Reads};
use std::collections::HashSet;
use std::io;

/// Fill unused native contig slots with intact read-derived fragments.
/// Prioritize the most distinct 31-mer evidence among wholly disjoint
/// candidates. A later additive pass fills free slots without replacing
/// or reordering existing contigs.
pub(crate) fn retain(
    contigs: &mut Vec<Vec<u8>>,
    reads: &Reads,
    limit: usize,
    supplied: Option<&str>,
) -> io::Result<usize> {
    if contigs.len() >= limit {
        return Ok(0);
    }
    let mut represented = HashSet::new();
    represent::covered(&mut represented, contigs, supplied)?;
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
    eprintln!(
        "IVANKA_NATIVE_FRAGMENT_TOTAL added={} limit={}",
        added, limit
    );
    Ok(added)
}

use super::{additive, extension, recycle, represent, support, Reads};
use std::collections::HashSet;
use std::io;

/// Fill unused native contig slots with intact read-derived fragments.
/// The baseline allocation is unchanged; a later additive pass may use only
/// slots it leaves free. Non-seed contigs can then be extended by an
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
    for (seq, observed_pairs) in &candidates {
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
    recycle::verified(contigs, &mut represented, &candidates, first, limit, reads);
    eprintln!(
        "IVANKA_NATIVE_FRAGMENT_TOTAL added={} limit={}",
        added, limit
    );
    Ok(added)
}

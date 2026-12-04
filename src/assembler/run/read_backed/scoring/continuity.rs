//! Local same-mate links supplement, but never replace, original-pair depth.
#[cfg(test)]
use super::rc;
use super::K;

fn complement(base: u8) -> Option<u8> {
    match base {
        b'A' => Some(b'T'),
        b'C' => Some(b'G'),
        b'G' => Some(b'C'),
        b'T' => Some(b'A'),
        _ => None,
    }
}

/// The index already proved an exact 31-mer match in one orientation.
/// Extend that anchor by two exact bases in the same mate and orientation.
/// Return the leftmost contig locus of the resulting 33-mer.
pub(super) fn link_locus(sequence: &[u8], read: &[u8], pos: usize, locus: usize) -> Option<usize> {
    let extra = read.get(pos + K..pos + K + 2)?;
    let reverse = [complement(extra[1])?, complement(extra[0])?];
    if sequence[locus..locus + K] == read[pos..pos + K] {
        (sequence.get(locus + K..locus + K + 2)? == extra).then_some(locus)
    } else {
        let start = locus.checked_sub(2)?;
        (sequence[start..locus] == reverse).then_some(start)
    }
}

/// Sum squared covered breadth within locally connected components.
///
/// An exact 33-mer supported by at least three distinct original pairs
/// connects its 31-mer start, intermediate and end loci. This neither
/// bridges a missing local link nor infers long-range haplotype phase.
/// Unlinked supported loci remain singleton components.
pub(super) fn squared_breadth(depth: &[u32], links: &[u32]) -> u128 {
    debug_assert_eq!(links.len(), depth.len().saturating_sub(2));
    let mut sum = 0u128;
    let mut component = 0u128;
    for (i, &count) in depth.iter().enumerate() {
        component += u128::from(count >= 3);
        let connected = links.get(i).is_some_and(|&n| n >= 3)
            || i.checked_sub(1)
                .and_then(|p| links.get(p))
                .is_some_and(|&n| n >= 3);
        if !connected {
            sum += component * component;
            component = 0;
        }
    }
    sum + component * component
}

#[cfg(test)]
#[path = "continuity_tests.rs"]
mod tests;

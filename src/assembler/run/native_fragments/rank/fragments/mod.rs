mod strand;
#[cfg(test)]
mod tests;
use strand::reverse;
// Require an exact suffix/prefix overlap within the original pair. A short
// insert may overlap below the canonical 31-mer size; ambiguity among equally
// long placements is handled separately.
const MIN_OVERLAP: usize = 16;

fn suffix_prefix(left: &[u8], right: &[u8]) -> Option<usize> {
    let longest = left.len().min(right.len());
    (MIN_OVERLAP..=longest)
        .rev()
        .find(|&n| left[left.len() - n..] == right[..n])
}

/// Reconstruct one observed fragment from a read and its own mate.
///
/// Only exact observed bases are used: the longest exact suffix/prefix overlap
/// is trimmed, never filled or invented. Distinct equally long placements
/// are ambiguous: retain the original read rather than an arbitrary join. Both
/// strand orientations of the mate are considered; the pair identity itself is the
/// canonical (lexically smaller) read observed by `pair_support`.
pub(crate) fn merge(read: &[u8], mate: Option<&[u8]>) -> Vec<u8> {
    let Some(mate) = mate else {
        return read.to_vec();
    };
    let reversed = reverse(mate);
    let mut best: Option<(usize, Vec<u8>)> = None;
    let mut ambiguous = false;
    for (left, right) in [
        (read, mate),
        (read, reversed.as_slice()),
        (mate, read),
        (reversed.as_slice(), read),
    ] {
        let Some(n) = suffix_prefix(left, right) else {
            continue;
        };
        if best.as_ref().is_some_and(|(length, _)| n < *length) {
            continue;
        }
        let mut joined = left.to_vec();
        joined.extend_from_slice(&right[n..]);
        if let Some((length, prior)) = &best {
            if n == *length {
                ambiguous |= &joined != prior && reverse(&joined) != *prior;
                continue;
            }
        }
        best = Some((n, joined));
        ambiguous = false;
    }
    if ambiguous {
        return read.to_vec();
    }
    best.map(|(_, joined)| joined)
        .unwrap_or_else(|| read.to_vec())
}

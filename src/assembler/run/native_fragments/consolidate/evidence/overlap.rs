use super::rc;

/// Orientation-invariant identity for a complete witness.
pub(super) fn canonical(seq: &[u8]) -> Vec<u8> {
    let reverse = rc(seq);
    if seq <= reverse.as_slice() {
        seq.to_vec()
    } else {
        reverse
    }
}

/// Reject equally long exact overlaps that imply different fragments.
/// A single observed pair establishes only a witness, not independent
/// full-fragment abundance or even proof against a library chimera.
pub(super) fn unique(read: &[u8], mate: &[u8]) -> Option<Vec<u8>> {
    let reverse = rc(mate);
    let mut best = 0;
    let mut output = None;
    let mut ambiguous = false;
    for (left, right) in [
        (read, mate),
        (read, reverse.as_slice()),
        (mate, read),
        (reverse.as_slice(), read),
    ] {
        let Some(n) = (16..=left.len().min(right.len()))
            .rev()
            .find(|&n| left[left.len() - n..] == right[..n])
        else {
            continue;
        };
        if n < best {
            continue;
        }
        let mut joined = left.to_vec();
        joined.extend_from_slice(&right[n..]);
        let seq = canonical(&joined);
        if n > best {
            best = n;
            output = Some(seq);
            ambiguous = false;
        } else if output.as_ref() != Some(&seq) {
            ambiguous = true;
        }
    }
    if ambiguous {
        None
    } else {
        output
    }
}

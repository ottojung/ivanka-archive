//! Experimental detection of a strongly enriched, shared 3' terminal motif.
//! No adapter dictionary or genome identity is used. A fixed-position
//! biological amplicon is not sufficient evidence: require diverse preceding
//! nucleotides in BOTH mate orientations, rare internal occurrences, and an
//! exact suffix on each trimmed read. This is a heuristic, not a proof of
//! adapter identity; ambiguous or insufficient evidence leaves reads intact.
pub(super) const SAMPLE_PAIRS: usize = 4096;
const ANCHOR: usize = 12;
const K: usize = super::K;
pub(super) type Pair = (Vec<u8>, Vec<u8>);
mod counts;
mod discover;
mod evidence;
pub(super) use discover::discover;
fn mate(pair: &Pair, side: usize) -> &[u8] {
    if side == 0 {
        &pair.0
    } else {
        &pair.1
    }
}

fn base_index(b: u8) -> Option<usize> {
    match b {
        b'A' => Some(0),
        b'C' => Some(1),
        b'G' => Some(2),
        b'T' => Some(3),
        _ => None,
    }
}

/// Preserve pair identities and order; do not change reads that lack the
/// exact learned suffix or would become too short for the ordinary index.
pub(super) fn trim(read: &mut Vec<u8>, tail: Option<&[u8]>) -> bool {
    if let Some(tail) = tail {
        if read.len() >= K + tail.len() && read.ends_with(tail) {
            read.truncate(read.len() - tail.len());
            return true;
        }
    }
    false
}

#[cfg(test)]
mod tests;

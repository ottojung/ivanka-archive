//! Read-derived terminal redundancy presentation.
//!
//! A leading copy repeated internally is a presentation artifact when the
//! original reads reject its terminal junction but support both boundaries
//! of the internal copy.  Supported terminal adjacencies are retained.
//! Only sequence boundaries and reads are consulted.

use super::{support, Reads, K};

const MIN_PREFIX: usize = 200;
const MIN_MIDDLE: usize = 1000;
const MIN_TAIL: usize = 200;
// Exact-read windows are symmetric about a junction: FLANK bases on each side.
// Missing the shorter window implies missing every longer one, so this veto
// cannot discard a junction that a longer-window rule would preserve.
const WINDOW: usize = 100;
const FLANK: usize = WINDOW / 2;

/// Length of a redundant terminal prefix to remove, or zero to preserve.
pub(in super::super) fn terminal_prefix_trim(sequence: &[u8], reads: &Reads) -> usize {
    if sequence.len() < MIN_PREFIX + MIN_MIDDLE + MIN_TAIL + K || reads.max_read_len < WINDOW {
        return 0;
    }
    let seed = &sequence[..K];
    let mut best: Option<(usize, usize)> = None;
    let mut offset = 1usize;
    while offset + K <= sequence.len() {
        if &sequence[offset..offset + K] == seed {
            let mut length = K;
            while offset + length < sequence.len()
                && length < offset
                && sequence[length] == sequence[offset + length]
            {
                length += 1;
            }
            if length >= MIN_PREFIX
                && offset >= length + MIN_MIDDLE
                && offset + length + MIN_TAIL <= sequence.len()
                && best.is_none_or(|(current, _)| length > current)
            {
                best = Some((length, offset));
            }
        }
        offset += 1;
    }
    let Some((length, offset)) = best else {
        return 0;
    };
    if support::present(&sequence[length - FLANK..length + FLANK], reads) {
        return 0;
    }
    if !support::present(&sequence[offset - FLANK..offset + FLANK], reads)
        || !support::present(
            &sequence[offset + length - FLANK..offset + length + FLANK],
            reads,
        )
    {
        return 0;
    }
    length
}

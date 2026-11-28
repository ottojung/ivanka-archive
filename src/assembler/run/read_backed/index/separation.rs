//! Read-blind boundary between two divergent traversals of one contig.
//! No truth, reference, family label or score reaches this decision.

use super::{private, uniqueness};

const MIN_PRIVATE: usize = 200;
const MIN_PIECE: usize = 1500;

/// Split only when both sides keep substantial private original-read support.
/// A pure duplicate or a short tandem repeat has none and stays whole, so the
/// established lossless path is preserved for every other contig.
pub(in crate::assembler::run::read_backed) fn boundary(
    sequence: &[u8],
    depth: &[u32],
) -> Option<usize> {
    let (_, first, second) = uniqueness::repeated_path(sequence)?;
    let low = (first + uniqueness::WINDOW).min(sequence.len());
    let high = second.min(sequence.len());
    if low + MIN_PIECE >= high || high + MIN_PIECE >= sequence.len() {
        return None;
    }
    let mut best = None;
    let step = ((high - low) / 64).max(128);
    for split in (low..=high).step_by(step) {
        let left = private::count(sequence, depth, (0, split), (split, sequence.len()));
        let right = private::count(sequence, depth, (split, sequence.len()), (0, split));
        if left.min(right) < MIN_PRIVATE {
            continue;
        }
        let quality = left.min(right) * 1000 / left.max(right).max(1);
        if best.is_none_or(|(_, previous): (usize, usize)| quality > previous) {
            best = Some((split, quality));
        }
    }
    best.map(|(split, _)| split)
}

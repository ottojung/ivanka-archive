//! Bounded terminal completion, only after an intact cycle reopening.
mod evidence;
#[cfg(test)]
mod tests;
use super::Entry;
use super::{rc, Reads};
const CHUNK: usize = 16;

pub(in super::super) fn recover_entries(
    mut entries: Vec<Entry>,
    repaired: bool,
    sequence: &[u8],
    reads: &Reads,
    native_len: usize,
) -> Vec<Entry> {
    if repaired
        && entries.len() == 1
        && entries[0].1 == sequence
        && sequence.iter().all(|b| b"ACGT".contains(b))
    {
        recover(
            &mut entries[0].1,
            reads,
            native_len.saturating_sub(sequence.len()),
        );
        let length = entries[0].1.len();
        if let Some((name, _)) = entries[0].0.rsplit_once(" len=") {
            entries[0].0 = format!("{name} len={length}");
        }
    }
    entries
}

/// Do not grow past the removed overlap budget or through ambiguous anchors.
/// Every chunk is contiguous within an original observed read; no score or reference enters.
fn recover(sequence: &mut Vec<u8>, reads: &Reads, mut budget: usize) {
    let original = sequence.len();
    for _ in 0..2 {
        while budget >= CHUNK {
            let Some(tail) = evidence::next(sequence, reads) else {
                break;
            };
            sequence.extend_from_slice(&tail);
            budget -= CHUNK;
        }
        *sequence = rc(sequence);
    }
    if sequence.len() != original {
        eprintln!(
            "IVANKA_REOPENED_TERMINAL_WITNESS added={}",
            sequence.len() - original
        );
    }
}

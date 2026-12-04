//! Bounded terminal completion, only after an intact cycle reopening.
mod evidence;
mod recovery;
mod robust;
#[cfg(test)]
mod tests;
use super::Entry;
use super::{rc, Reads};
use recovery::recover;
const CHUNK: usize = 16;

pub(in super::super) fn recover_entries(
    mut entries: Vec<Entry>,
    repaired: bool,
    sequence: &[u8],
    reads: &Reads,
    native_len: usize,
    paired: bool,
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
            paired,
        );
        let length = entries[0].1.len();
        if let Some((name, _)) = entries[0].0.rsplit_once(" len=") {
            entries[0].0 = format!("{name} len={length}");
        }
    }
    entries
}

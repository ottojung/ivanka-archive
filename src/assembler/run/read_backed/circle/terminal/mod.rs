//! Bounded original-read terminal completion of intact paths.
mod evidence;
mod ordinary;
mod recovery;
mod robust;
#[cfg(test)]
mod tests;
use super::Entry;
use super::{rc, rolling_canonical_kmers, Reads, K};
use recovery::recover;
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

pub(in super::super) use ordinary::recover_ordinary_entries;

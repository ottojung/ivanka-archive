//! Conservative one-chunk terminal rescue on an intact, supported linear path.
use super::{rc, robust, rolling_canonical_kmers, Entry, Reads, CHUNK, K};
mod novelty;
use novelty::novel;
#[cfg(test)]
pub(super) use novelty::novel as test_novel;

fn recover(sequence: &mut Vec<u8>, reads: &Reads) {
    // Exactly one full observed chunk per terminal, never a chain of
    // speculative overhangs. robust::next already requires a unique exact
    // 64-base anchor and five distinct agreeing pair sequence signatures.
    for _ in 0..2 {
        if let Some(tail) = robust::next(sequence, reads) {
            if novel(sequence, &tail) {
                sequence.extend_from_slice(&tail);
            }
        }
        *sequence = rc(sequence);
    }
}

pub(in super::super::super) fn recover_ordinary_entries(
    mut entries: Vec<Entry>,
    sequence: &[u8],
    reads: &Reads,
) -> Vec<Entry> {
    if entries.len() == 1
        && entries[0].1 == sequence
        && sequence.iter().all(|b| b"ACGT".contains(b))
    {
        recover(&mut entries[0].1, reads);
        let length = entries[0].1.len();
        if length > sequence.len() {
            eprintln!(
                "IVANKA_LINEAR_TERMINAL_WITNESS added={}",
                length - sequence.len()
            );
            if let Some((name, _)) = entries[0].0.rsplit_once(" len=") {
                entries[0].0 = format!("{name} len={length}");
            }
        }
    }
    entries
}

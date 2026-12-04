//! Recover an entire observed chunk, never a per-base mosaic.
use super::{rc, Reads, CHUNK};
use std::collections::HashMap;
mod paired;
mod vote;
pub(super) use paired::next as paired_next;

pub(super) fn next(sequence: &[u8], reads: &Reads) -> Option<[u8; CHUNK]> {
    const ANCHOR: usize = 64;
    let anchor = sequence.get(sequence.len().checked_sub(ANCHOR)?..)?;
    let reversed = rc(anchor);
    if sequence
        .windows(ANCHOR)
        .filter(|w| *w == anchor || *w == reversed)
        .count()
        != 1
    {
        return None;
    }
    let (tails, ids) = reads.overhangs_with_ids(sequence);
    let mut pairs = HashMap::new();
    for (tail, id) in tails.iter().zip(ids) {
        let read = reads.seqs.get(id as usize * 2)?;
        if read.len().saturating_sub(tail.len()) < ANCHOR {
            continue;
        }
        let chunk = &tail[..tail.len().min(CHUNK)];
        if chunk.is_empty() || !chunk.iter().all(|b| b"ACGT".contains(b)) {
            continue;
        }
        let p = reads
            .seqs
            .get(id as usize / 2 * 4..id as usize / 2 * 4 + 4)?;
        let key = (p[0].as_slice(), p[2].as_slice()).min((p[3].as_slice(), p[1].as_slice()));
        let value = pairs.entry(key).or_insert(Some(chunk));
        if let Some(old) = *value {
            if chunk.starts_with(old) {
                *value = Some(chunk);
            } else if !old.starts_with(chunk) {
                *value = None;
            }
        }
    }
    vote::choose(pairs.values().copied())
}

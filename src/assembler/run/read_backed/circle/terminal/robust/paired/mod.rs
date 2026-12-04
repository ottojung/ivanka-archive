//! Original complete-pair evidence disambiguates an observed terminal chunk.
use super::{rc, vote, Reads, CHUNK};
use std::collections::HashMap;
mod geometry;
#[cfg(test)]
mod tests;

pub(in super::super) fn next(sequence: &[u8], reads: &Reads) -> Option<[u8; CHUNK]> {
    let anchor = sequence.get(sequence.len().checked_sub(64)?..)?;
    let reversed = rc(anchor);
    if sequence
        .windows(64)
        .filter(|w| *w == anchor || *w == reversed)
        .count()
        != 1
    {
        return None;
    }
    let (tails, ids) = reads.overhangs_with_ids(sequence);
    let mut pairs = HashMap::new();
    for (tail, id) in tails.iter().zip(ids) {
        let id = id as usize;
        let read = reads.seqs.get(id * 2 + 1)?;
        let mate = reads.seqs.get((id ^ 1) * 2)?;
        if !geometry::corroborated(sequence, read, mate, tail) {
            continue;
        }
        let chunk = &tail[..tail.len().min(CHUNK)];
        if !chunk.iter().all(|b| b"ACGT".contains(b)) {
            continue;
        }
        let p = reads.seqs.get(id / 2 * 4..id / 2 * 4 + 4)?;
        let a = p[0].as_slice().min(p[1].as_slice());
        let b = p[2].as_slice().min(p[3].as_slice());
        let value = pairs.entry((a.min(b), a.max(b))).or_insert(Some(chunk));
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

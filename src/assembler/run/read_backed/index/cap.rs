//! Bound each contiguous candidate group while the index is constructed.
const LIMIT: usize = 8;
// A real window's starting position cannot be usize::MAX. A temporary
// tombstone remembers a discarded group until a different candidate arrives.
const DISCARDED: usize = usize::MAX;

pub(super) fn push(loci: &mut Vec<(usize, usize)>, candidate: usize, position: usize) {
    debug_assert_ne!(position, DISCARDED);
    if let Some(&(previous, last_pos)) = loci.last() {
        debug_assert!(previous <= candidate);
        if last_pos == DISCARDED {
            if previous == candidate {
                return;
            }
            loci.pop();
        } else if loci.len() >= LIMIT && loci[loci.len() - LIMIT].0 == candidate {
            // Candidate groups are contiguous and never contain more than
            // LIMIT live entries. Erase this ambiguous group, not its peers.
            loci.truncate(loci.len() - LIMIT);
            loci.push((candidate, DISCARDED));
            return;
        }
    }
    loci.push((candidate, position));
}

pub(super) fn finish(loci: &mut Vec<(usize, usize)>) -> bool {
    if loci.last().is_some_and(|&(_, pos)| pos == DISCARDED) {
        loci.pop();
    }
    !loci.is_empty()
}

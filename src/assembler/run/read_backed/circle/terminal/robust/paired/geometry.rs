// Rightward extension uses the reverse complement of a right read, with
// its original mate uniquely placed upstream on the current linear path.
pub(super) fn corroborated(sequence: &[u8], oriented: &[u8], mate: &[u8], tail: &[u8]) -> bool {
    let Some(overlap) = oriented.len().checked_sub(tail.len()) else {
        return false;
    };
    let Some(start) = sequence.len().checked_sub(overlap) else {
        return false;
    };
    if overlap < 64
        || mate.len() < 31
        || tail.is_empty()
        || oriented.get(..overlap) != Some(&sequence[start..])
        || oriented.get(overlap..) != Some(tail)
    {
        return false;
    }
    let mut placements = sequence
        .windows(mate.len())
        .enumerate()
        .filter(|(_, w)| *w == mate)
        .map(|(i, _)| i);
    let Some(pos) = placements.next() else {
        return false;
    };
    placements.next().is_none() && pos <= start && sequence.len() + tail.len() - pos <= 2000
}

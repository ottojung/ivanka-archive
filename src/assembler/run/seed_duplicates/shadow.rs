use super::{rc, shadow_counts::rare, HashMap};
mod multi;

/// A single-base shadow must have a unique, ungapped, contained placement.
/// Repeated anchors or a second substitution are deliberately inconclusive.
fn placement(seq: &[u8], seed: &[u8]) -> Option<(usize, usize)> {
    const K: usize = 31;
    if seq.len() < 2 * K || seq.len() > seed.len() {
        return None;
    }
    let offsets: Vec<_> = seed
        .windows(seq.len())
        .enumerate()
        .filter(|(_, w)| w[..K] == seq[..K] || w[w.len() - K..] == seq[seq.len() - K..])
        .take(2)
        .collect();
    let [(start, old)] = offsets.as_slice() else {
        return None;
    };
    let mut mismatches = old
        .iter()
        .zip(seq)
        .enumerate()
        .filter_map(|(i, (a, b))| (a != b).then_some(i));
    let pos = mismatches.next()?;
    mismatches.next().is_none().then_some((*start, pos))
}

pub(super) fn low_abundance(seq: &[u8], seeds: &[Vec<u8>], counts: &HashMap<u64, u32>) -> bool {
    // Preserve the original single-seed rule. With several seeds, require
    // a unique anchored placement across every seed and both orientations.
    let [seed] = seeds else {
        return multi::unique_rare(seq, seeds, counts);
    };
    rare_against(seq, seed, counts)
}

pub(super) fn rare_against(seq: &[u8], seed: &[u8], counts: &HashMap<u64, u32>) -> bool {
    let reverse = rc(seq);
    let matches: Vec<_> = [seq, reverse.as_slice()]
        .into_iter()
        .filter_map(|s| placement(s, seed).map(|(o, p)| (s, o, p)))
        .collect();
    let [(s, o, p)] = matches.as_slice() else {
        return false;
    };
    rare(s, &seed[*o..*o + s.len()], *p, counts)
}

use super::{canonical_kmer, HashMap};
/// Require low alternate support in every matched local 31-mer context.
pub(super) fn rare(seq: &[u8], old: &[u8], pos: usize, counts: &HashMap<u64, u32>) -> bool {
    let mut informative = 0;
    for i in pos.saturating_sub(30)..=pos.min(seq.len() - 31) {
        let (Some(a), Some(b)) = (
            canonical_kmer(&seq[i..i + 31]),
            canonical_kmer(&old[i..i + 31]),
        ) else {
            return false;
        };
        let x = u64::from(*counts.get(&a).unwrap_or(&0));
        let y = u64::from(*counts.get(&b).unwrap_or(&0));
        if a == b || (x + y > 0 && 100 * x >= 15 * (x + y)) {
            return false;
        }
        informative += usize::from(x + y >= 100);
    }
    informative >= 3
}

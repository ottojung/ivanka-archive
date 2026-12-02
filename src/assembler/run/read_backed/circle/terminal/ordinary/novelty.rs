use super::{rolling_canonical_kmers, CHUNK, K};
use std::collections::HashSet;
/// Reject any extension which traverses an already represented k-mer,
/// including an internal repeat in the new chunk itself. This is deliberately
/// conservative: it cannot distinguish legitimate additional repeat copies.
pub(in super::super) fn novel(sequence: &[u8], tail: &[u8; CHUNK]) -> bool {
    let Some(prefix) = sequence.get(sequence.len().saturating_sub(K - 1)..) else {
        return false;
    };
    if prefix.len() != K - 1 {
        return false;
    }
    let mut seen: HashSet<_> = rolling_canonical_kmers(sequence).collect();
    let mut junction = prefix.to_vec();
    junction.extend_from_slice(tail);
    let novel = rolling_canonical_kmers(&junction).all(|word| seen.insert(word));
    novel
}

use super::{cap, key, Hits, K};

/// Odd-length DNA words have distinct forward and reverse complements.
/// Their ordered location lists are identical, so store one canonical key.
/// Limit positional ambiguity separately for each candidate, not across paths.
pub(crate) fn build(contigs: &[Vec<u8>]) -> Hits {
    let mut index = Hits::new();
    for (candidate, sequence) in contigs.iter().enumerate() {
        for (position, window) in sequence.windows(K).enumerate() {
            if let Some(identity) = key(window) {
                cap::push(index.entry(identity).or_default(), candidate, position);
            }
        }
    }
    index.retain(|_, loci| cap::finish(loci));
    index
}

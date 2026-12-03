//! Candidate 31-mer occurrences, indexed by orientation-independent identity.
mod build;
#[cfg(test)]
mod tests;
use super::rolling_canonical_positions;
#[cfg(test)]
use super::{rolling_canonical_kmers, K};
use std::collections::HashMap;
pub(super) type Hits = HashMap<u64, Vec<(usize, usize)>>;
pub(super) use build::build;

#[cfg(test)]
pub(super) fn key(window: &[u8]) -> Option<u64> {
    if window.len() != K {
        return None;
    }
    rolling_canonical_kmers(window).next()
}

//! Candidate 31-mer occurrences, retaining both sequence orientations.
#[cfg(any(test, feature = "ouj-repeated-placement"))]
mod bounded;
mod build;
#[cfg(test)]
mod tests;
use super::K;
use std::collections::HashMap;
pub(super) type Key = [u8; K];
pub(super) type Hits = HashMap<Key, Vec<(usize, usize)>>;
pub(super) use build::build;

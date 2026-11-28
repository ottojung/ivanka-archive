//! Candidate 31-mer occurrences, retaining both sequence orientations.
mod build;
#[cfg(test)]
mod fixtures;
mod private;
mod seed;
pub(super) mod separation;
#[cfg(test)]
mod separation_tests;
pub(super) mod uniqueness;
#[cfg(test)]
mod uniqueness_controls;
#[cfg(test)]
mod uniqueness_tests;
use super::K;
use std::collections::HashMap;
pub(super) type Key = [u8; K];
pub(super) type Hits = HashMap<Key, Vec<(usize, usize)>>;
pub(super) use build::build;

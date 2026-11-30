use super::dna::{encode, INDEX_STEP, K};
use super::types::Hit;
mod scan;
mod storage;
pub(crate) use storage::HitIndex;

pub(super) fn build_index(seqs: &[Vec<u8>]) -> HitIndex {
    HitIndex::build(seqs)
}

#[cfg(test)]
mod test;

use super::dna::{encode, INDEX_STEP, K};
use super::types::Hit;
mod compact;
pub(super) use compact::build_index;
pub(crate) use compact::ReadIndex;
#[cfg(test)]
use std::collections::HashMap;

mod rolling;
use rolling::rolling_index;

/// Index sparsely sampled read windows and include the terminal window.
/// A terminal anchor is added only when it is absent from the sampling grid.
pub(super) fn visit_hits(seqs: &[Vec<u8>], mut visit: impl FnMut(u64, Hit)) {
    for (idx, seq) in seqs.iter().enumerate() {
        if seq.len() < K || seq.len() > u16::MAX as usize {
            continue;
        }
        let mut previous = None;
        for pos in (0..=seq.len() - K).step_by(INDEX_STEP) {
            let key = rolling_index(seq, pos, previous);
            previous = key;
            if let Some(kmer) = key {
                visit(
                    kmer,
                    Hit {
                        read: idx as u32,
                        pos: pos as u16,
                    },
                );
            }
        }
        // The terminal anchor may already be on the sampled grid.
        let terminal = seq.len() - K;
        if !terminal.is_multiple_of(INDEX_STEP) {
            if let Some(kmer) = encode(&seq[terminal..]) {
                visit(
                    kmer,
                    Hit {
                        read: idx as u32,
                        pos: terminal as u16,
                    },
                );
            }
        }
    }
}
#[cfg(test)]
mod test;

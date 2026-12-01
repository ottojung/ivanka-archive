use super::{rc, rolling_canonical_kmers};
use std::collections::HashSet;

pub(super) struct Extension {
    pub(super) slot: usize,
    pub(super) seq: Vec<u8>,
    pub(super) gain: usize,
    support: usize,
}

/// Keep the old orientation and require every old base to remain intact.
pub(super) fn containing(old: &[u8], seq: &[u8]) -> Option<Vec<u8>> {
    if seq.len() <= old.len() || old.is_empty() {
        return None;
    }
    if seq.windows(old.len()).any(|w| w == old) {
        return Some(seq.to_vec());
    }
    let reversed = rc(seq);
    (rc(&reversed) == seq && reversed.windows(old.len()).any(|w| w == old)).then_some(reversed)
}

pub(super) fn best(
    contigs: &[Vec<u8>],
    represented: &HashSet<u64>,
    candidates: &[(Vec<u8>, usize)],
) -> Option<Extension> {
    let mut best: Option<Extension> = None;
    for (slot, old) in contigs.iter().enumerate() {
        for (seq, support) in candidates {
            let Some(seq) = containing(old, seq) else {
                continue;
            };
            let gain = rolling_canonical_kmers(&seq)
                .filter(|k| !represented.contains(k))
                .collect::<HashSet<_>>()
                .len();
            if gain > 0
                && best
                    .as_ref()
                    .is_none_or(|b| (gain, *support) > (b.gain, b.support))
            {
                best = Some(Extension {
                    slot,
                    seq,
                    gain,
                    support: *support,
                });
            }
        }
    }
    best
}

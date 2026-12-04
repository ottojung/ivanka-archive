use super::{encode, Index, K};

impl Index<'_> {
    // Two nonoverlapping exact anchors are complete for a single substitution:
    // at least one must survive. Reject multiple plausible placements instead
    // of choosing the highest-scoring occurrence, and never bridge indels.
    pub(super) fn unique_near(&self, read: &[u8]) -> Option<usize> {
        let mut found = None;
        for offset in [0, read.len() - K] {
            let Some(key) = encode(&read[offset..offset + K]) else {
                continue;
            };
            let Some(locations) = self.locations.get(&key) else {
                continue;
            };
            for &position in locations {
                let Some(start) = position.checked_sub(offset) else {
                    continue;
                };
                if found == Some(start) {
                    continue;
                }
                let Some(candidate) = self.sequence.get(start..start + read.len()) else {
                    continue;
                };
                if single_substitution(read, candidate) {
                    if found.is_some() {
                        return None;
                    }
                    found = Some(start);
                }
            }
        }
        found
    }
}

fn single_substitution(read: &[u8], candidate: &[u8]) -> bool {
    let mut mismatches = 0;
    for (&a, &b) in read.iter().zip(candidate) {
        if !matches!(a, b'A' | b'C' | b'G' | b'T') || !matches!(b, b'A' | b'C' | b'G' | b'T') {
            return false;
        }
        if a != b {
            mismatches += 1;
            if mismatches > 1 {
                return false;
            }
        }
    }
    true
}

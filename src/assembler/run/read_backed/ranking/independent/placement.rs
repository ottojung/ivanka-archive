mod near;
use super::{encode, K};
use std::collections::HashMap;

pub(super) struct Index<'a> {
    sequence: &'a [u8],
    locations: HashMap<u64, Vec<usize>>,
}

impl<'a> Index<'a> {
    pub(super) fn new(sequence: &'a [u8]) -> Self {
        let mut locations: HashMap<u64, Vec<usize>> = HashMap::new();
        for (i, kmer) in sequence.windows(K).enumerate() {
            if let Some(key) = encode(kmer) {
                locations.entry(key).or_default().push(i);
            }
        }
        Self {
            sequence,
            locations,
        }
    }

    fn unique_exact(&self, read: &[u8]) -> Option<usize> {
        let key = encode(read.get(..K)?)?;
        let mut matches = self
            .locations
            .get(&key)?
            .iter()
            .copied()
            .filter(|&i| self.sequence.get(i..i + read.len()) == Some(read));
        let first = matches.next()?;
        matches.next().is_none().then_some(first)
    }

    fn unique(&self, read: &[u8]) -> Option<usize> {
        if read.len() < 2 * K {
            self.unique_exact(read)
        } else {
            self.unique_near(read)
        }
    }

    // Same-contig, inward-facing uniquely placed complete mates. A generous
    // short-read span bound excludes widely separated accidental matches.
    pub(super) fn inward(&self, left: &[u8], right_rc: &[u8]) -> bool {
        let (Some(a), Some(b)) = (self.unique(left), self.unique(right_rc)) else {
            return false;
        };
        a <= b && b + right_rc.len() - a <= 2000
    }

    pub(super) fn paired(&self, pair: &[Vec<u8>]) -> bool {
        self.inward(&pair[0], &pair[3]) ^ self.inward(&pair[2], &pair[1])
    }
}

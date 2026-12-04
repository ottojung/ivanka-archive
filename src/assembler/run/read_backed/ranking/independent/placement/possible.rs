//! Ambiguous exact matches are not positive evidence of independence.
use super::{encode, Index, K};

impl Index<'_> {
    fn exact_positions<'a>(&'a self, read: &'a [u8]) -> impl Iterator<Item = usize> + 'a {
        let key = read.get(..K).and_then(encode);
        key.and_then(|k| self.locations.get(&k))
            .into_iter()
            .flatten()
            .copied()
            .filter(|&i| self.sequence.get(i..i + read.len()) == Some(read))
    }

    pub(in super::super) fn possible_inward(&self, left: &[u8], right: &[u8]) -> bool {
        if right.len() > 2000 {
            return false;
        }
        let mut starts = self.exact_positions(left);
        let mut ends = self.exact_positions(right);
        let mut a = starts.next();
        let mut b = ends.next();
        // Both occurrence streams are in coordinate order. Linear merge,
        // not a Cartesian product of repetitive anchor hits.
        while let (Some(i), Some(j)) = (a, b) {
            if i > j {
                b = ends.next();
            } else if j - i <= 2000 - right.len() {
                return true;
            } else {
                a = starts.next();
            }
        }
        false
    }

    pub(in super::super) fn compatible(&self, pair: &[Vec<u8>]) -> bool {
        self.possible_inward(&pair[0], &pair[3]) || self.possible_inward(&pair[2], &pair[1])
    }
}

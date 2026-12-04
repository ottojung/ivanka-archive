use super::K;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Placement {
    pub(super) start: isize,
    pub(super) forward: bool,
}

#[derive(Default)]
pub(super) struct Anchors {
    placement: Option<Placement>,
    first: usize,
    last: usize,
    conflict: bool,
}

impl Anchors {
    pub(super) fn add(&mut self, sequence: &[u8], read: &[u8], pos: usize, locus: usize) {
        let forward = sequence[locus..locus + K] == read[pos..pos + K];
        let offset = if forward { pos } else { read.len() - pos - K };
        let hit = Placement {
            start: locus as isize - offset as isize,
            forward,
        };
        if let Some(old) = self.placement {
            self.conflict |= old != hit;
        } else {
            self.placement = Some(hit);
            self.first = pos;
        }
        self.last = pos;
    }

    pub(super) fn resolved(&self) -> Option<Placement> {
        if self.conflict || self.last.saturating_sub(self.first) < K {
            None
        } else {
            self.placement
        }
    }
}

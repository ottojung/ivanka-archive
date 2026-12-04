//! Positive unique placement and possible exact compatibility are distinct.
pub(in super::super) struct PairEvidence {
    pub(in super::super) unique: Vec<u16>,
    pub(in super::super) compatible: Vec<u16>,
}

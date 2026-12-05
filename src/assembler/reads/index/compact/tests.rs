use super::{Bucket, Hit, ReadIndex};

impl ReadIndex {
    pub(in crate::assembler::reads) fn iter(&self) -> impl Iterator<Item = (u64, &[Hit])> {
        self.buckets
            .keys()
            .map(|key| (*key, self.get(key).unwrap()))
    }
}

impl FromIterator<(u64, Vec<Hit>)> for ReadIndex {
    fn from_iter<T: IntoIterator<Item = (u64, Vec<Hit>)>>(iter: T) -> Self {
        let mut index = Self::default();
        for (key, hits) in iter {
            let start = index.hits.len();
            let len = hits.len();
            index.hits.extend(hits);
            assert!(index.buckets.insert(key, Bucket { start, len }).is_none());
        }
        index
    }
}

use super::{CacheStorage, ReadOverhangs};
use std::mem::size_of;
use std::rc::Rc;

// Limit retained capacity, not the number of reads considered by extension.
const BUDGET: usize = 8 * 1024 * 1024;
const ENTRY_LIMIT: usize = 256;

fn bytes(key: &[u8], value: &ReadOverhangs) -> usize {
    let vectors = value.0.capacity().saturating_mul(size_of::<Vec<u8>>());
    let payload = value
        .0
        .iter()
        .fold(vectors, |n, v| n.saturating_add(v.capacity()));
    payload
        .saturating_add(value.1.capacity().saturating_mul(size_of::<u32>()))
        .saturating_add(key.len())
        .saturating_add(size_of::<ReadOverhangs>() + 128)
}

impl CacheStorage {
    pub(super) fn get(&self, key: &[u8]) -> Option<&Rc<ReadOverhangs>> {
        self.entries.get(key)
    }

    #[cfg(test)]
    pub(super) fn len(&self) -> usize {
        self.entries.len()
    }

    pub(super) fn remember(&mut self, key: &[u8], value: &Rc<ReadOverhangs>) {
        let cost = bytes(key, value);
        if cost > BUDGET {
            return;
        }
        if self.entries.len() >= ENTRY_LIMIT || self.bytes.saturating_add(cost) > BUDGET {
            self.entries.clear();
            self.bytes = 0;
        }
        // Called only for misses. Retained Rc values remain valid after eviction.
        self.entries.insert(key.to_vec(), Rc::clone(value));
        self.bytes += cost;
    }
}

#[cfg(test)]
mod tests;

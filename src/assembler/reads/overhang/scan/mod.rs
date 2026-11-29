mod hit;
mod match_hit;
mod rolling;
#[cfg(test)]
pub(super) mod test_oracle;
#[cfg(test)]
mod test_prefilter_edges;
#[cfg(test)]
use super::{build_index, rc};
pub(super) use super::{encode, Hit, Reads, K};
pub(crate) use rolling::rolling_query;
// Scan successive query 31-mers by shifting their two-bit codes rather than
// re-encoding 31 bases on every overlapping index lookup.
impl Reads {
    // Returns overhangs from reads overlapping the right end of contig. No aligner or
    // read mapper: a k-mer is only an inverted-index lookup; the full overlap must be exact.
    pub(crate) fn overhangs_with_ids(&self, contig: &[u8]) -> (Vec<Vec<u8>>, Vec<u32>) {
        if contig.len() < K {
            return (Vec::new(), Vec::new());
        }
        // An extending read may overlap up to its own length minus one.
        // Only the final read-length bases can anchor a read that extends
        // the contig; earlier matches cannot contribute a suffix.
        let start = contig
            .len()
            .saturating_sub(self.max_read_len.saturating_sub(1));
        // Two orientations share one bit per original FASTQ read.
        let read_count = self.seqs.len().div_ceil(2);
        let mut used = vec![0u64; read_count.div_ceil(64)];
        let mut ext = Vec::new();
        let mut ids = Vec::new();
        let mut previous = None;
        for q in start..=contig.len() - K {
            let key = rolling_query(contig, q, previous);
            previous = key;
            let Some(key) = key else {
                continue;
            };
            let Some(hits) = self.index.get(&key) else {
                continue;
            };
            // Pathological repetitive k-mers cannot be used as reliable extension anchors.
            if hits.len() > 50000 {
                continue;
            }
            hit::collect(contig, self, hits, q, &mut used, &mut ext, &mut ids);
        }
        (ext, ids)
    }
}

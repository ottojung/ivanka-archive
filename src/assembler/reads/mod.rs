mod dna;
mod fastq;
mod index;
mod input;
mod load;
mod overhang;
mod types;
pub(super) use dna::{
    decode, encode, rc, rolling_canonical_kmers, K, MAX_CONTIG_LENGTH, MAX_EXTENSION,
};
pub(super) use input::fasta_seeds;
pub(super) use types::Reads;
#[cfg(test)]
pub(crate) fn from_sequences(seqs: Vec<Vec<u8>>) -> Reads {
    use dna::{encode, INDEX_STEP, K};
    use types::Hit;
    let mut index: std::collections::HashMap<u64, Vec<types::Hit>> =
        std::collections::HashMap::new();
    for (idx, seq) in seqs.iter().enumerate() {
        if seq.len() < K {
            continue;
        }
        for pos in (0..=seq.len() - K).step_by(INDEX_STEP) {
            if let Some(key) = encode(&seq[pos..pos + K]) {
                index.entry(key).or_default().push(Hit {
                    read: idx as u32,
                    pos: pos as u16,
                });
            }
        }
    }
    let max_read_len = seqs.iter().map(Vec::len).max().unwrap_or(0);
    Reads {
        seqs,
        index,
        seed_counts: Default::default(),
        max_read_len,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    }
}

#[cfg(test)]
mod test_input;
#[cfg(test)]
mod test_overhang;

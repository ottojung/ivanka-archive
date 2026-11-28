use super::ranking_score::{ranked_candidates, supported_snv_alternative};
use super::reads::{encode, rolling_canonical_kmers, K};
use std::collections::{HashMap, HashSet};
mod evaluation;
mod exclusive;
mod kmer;
mod redundancy;
mod report;
mod selection;
mod selection_read;
pub(super) type ContigSelection = (Vec<Vec<u8>>, Vec<(Vec<u8>, usize)>);
pub(crate) use exclusive::EXCLUSIVE_EVIDENCE_FLOOR;
pub(super) use kmer::canonical_kmer;
pub(super) use selection::select_supported_contigs_with_kmers;
pub(super) use selection_read::select_with_read_evidence;
pub(super) fn select_supported_contigs(
    seqs: Vec<Vec<u8>>,
    counts: Vec<usize>,
    n: usize,
    protected: usize,
) -> Vec<Vec<u8>> {
    select_supported_contigs_with_kmers(seqs, counts, n, protected, &HashMap::new()).0
}

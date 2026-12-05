use super::{
    count_sampled_seed_kmers, io, mate_headers, rc, read_open, shared_tail, validate,
    FastqSeqReader, HashMap,
};
mod accumulate;
mod reader;
use accumulate::append_pair;
use reader::next_pair;
/// Load mates together, rejecting unequal counts or mismatched identities.
/// Each original read is followed by its reverse complement in the index.
/// Seed-depth sampling is bounded independently of the number of indexed pairs.
pub(super) fn parse_pairs(
    fq1: &str,
    fq2: &str,
    max_pairs: Option<usize>,
) -> io::Result<super::LoadedPairs> {
    let mut r1 = FastqSeqReader::new(read_open(fq1)?);
    let mut r2 = FastqSeqReader::new(read_open(fq2)?);
    let limit = max_pairs.unwrap_or(usize::MAX);
    let (sample, ended) = reader::prefix(&mut r1, &mut r2, limit.min(shared_tail::SAMPLE_PAIRS))?;
    let tail = shared_tail::discover(&sample);
    let mut seqs = Vec::new();
    let mut seed_counts = HashMap::new();
    let mut pairs = 0usize;
    let mut trimmed = 0;
    for pair in sample {
        trimmed += append_pair(
            pair,
            tail.as_deref(),
            &mut seqs,
            &mut seed_counts,
            &mut pairs,
        );
    }
    while !ended && pairs < limit {
        let Some(pair) = next_pair(&mut r1, &mut r2)? else {
            break;
        };
        trimmed += append_pair(
            pair,
            tail.as_deref(),
            &mut seqs,
            &mut seed_counts,
            &mut pairs,
        );
    }
    accumulate::report(tail.as_deref(), trimmed);
    Ok((seqs, seed_counts, pairs))
}

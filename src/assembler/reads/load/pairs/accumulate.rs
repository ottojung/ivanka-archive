use super::{count_sampled_seed_kmers, rc, shared_tail, HashMap};
pub(super) fn append_pair(
    pair: shared_tail::Pair,
    tail: Option<&[u8]>,
    seqs: &mut Vec<Vec<u8>>,
    seed_counts: &mut HashMap<u64, u32>,
    pairs: &mut usize,
) -> usize {
    let mut trimmed = 0;
    for mut read in [pair.0, pair.1] {
        trimmed += usize::from(shared_tail::trim(&mut read, tail));
        if *pairs < 50000 {
            count_sampled_seed_kmers(&read, seed_counts);
        }
        let reverse = rc(&read);
        seqs.push(read);
        seqs.push(reverse);
    }
    *pairs += 1;
    if pairs.is_multiple_of(1000000) {
        eprintln!("loaded {} read pairs", pairs);
    }
    trimmed
}

pub(super) fn report(tail: Option<&[u8]>, trimmed: usize) {
    if let Some(tail) = tail {
        eprintln!(
            "IVANKA_SHARED_TERMINAL_MOTIF length={} trimmed_reads={}",
            tail.len(),
            trimmed
        );
    }
}

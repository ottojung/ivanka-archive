use super::{decode, extend, HashSet, Reads};
mod selection;

/// Independently examine the highest-depth seeds within the rescue budget.
/// Repeated seed identities are skipped; contigs are not consumed or merged.
pub(super) fn assemble_deep(
    reads: &Reads,
    contigs: &mut Vec<Vec<u8>>,
    supporting_counts: &mut Vec<usize>,
    rescue_limit: usize,
    attempted_seeds: &HashSet<u64>,
) {
    let deep = selection::new_seeds(&reads.seed_counts, attempted_seeds);
    let mut rescued = 0usize;
    for (seed, count) in deep.into_iter().take(rescue_limit) {
        let (seq, support) = extend(decode(seed), &reads, 4, 1);
        if seq.is_empty() {
            continue;
        }
        if !contigs
            .iter()
            .any(|c| c.windows(seq.len()).any(|w| w == seq))
        {
            contigs.push(seq);
            supporting_counts.push(support);
            rescued += 1;
            if rescued.is_multiple_of(20) {
                eprintln!("high-depth rescue considered seed support {}", count);
            }
        }
    }
    eprintln!(
        "Ivanka supplementary high-depth seeds produced {} novel contigs",
        rescued
    );
}

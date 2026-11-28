use super::{circle, index, ranking, scoring::Statistics, tiling, Entry, Reads};

// A component with a read-unsubstantiated internal join contributes both
// flanks instead of one bridge. Every rendered piece is a subsequence of the
// native contig; no base is invented, reordered or reoriented across the gap.
pub(super) fn component(
    contigs: &[Vec<u8>],
    reads: &Reads,
    statistics: &Statistics,
    chosen: usize,
) -> Vec<Entry> {
    let joined = ranking::junction(&statistics.depth[chosen], &statistics.spans[chosen]);
    let native = &contigs[chosen];
    let repaired = if joined.is_some() {
        None
    } else {
        circle::repair(native, &statistics.depth[chosen], reads)
    };
    let (sequence, depth): (&[u8], &[u32]) = match &repaired {
        Some((seq, depths)) => (seq, depths),
        None => (native, &statistics.depth[chosen]),
    };
    let header = format!(">ivanka_{}", chosen + 1);
    if repaired.is_some() {
        eprintln!("IVANKA_READ_BACKED_REOPENED_CYCLE len={}", sequence.len());
    }
    let intervals = match (joined, index::separation::boundary(sequence, depth)) {
        (None, Some(split)) => {
            eprintln!(
                "IVANKA_READ_BACKED_PATH_SEPARATED split={split} len={}",
                sequence.len()
            );
            vec![(0, split), (split, sequence.len())]
        }
        (junction, _) => ranking::pieces(junction, sequence.len()),
    };
    intervals
        .into_iter()
        .enumerate()
        .flat_map(|(index, (from, to))| {
            let name = format!("{header} len={}", to - from);
            let name = if index == 0 {
                name
            } else {
                format!("{name}_flank{}", index + 1)
            };
            tiling::present(sequence, depth, (from, to), &name)
        })
        .collect()
}

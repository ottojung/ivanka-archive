use super::{novelty, Entry, K};

/// Append at most one strong, novel island entirely outside the old output.
/// Never join disconnected evidence or change the previously emitted entries.
pub(in super::super) fn append(
    entries: &mut Vec<Entry>,
    sequence: &[u8],
    depth: &[u32],
    primary: (usize, usize),
    unrepaired: bool,
) {
    if !unrepaired || entries.len() >= 16 || primary == (0, sequence.len()) {
        return;
    }
    let good = depth
        .iter()
        .enumerate()
        .filter(|&(_, &v)| v >= 3)
        .map(|(i, _)| i)
        .collect::<Vec<_>>();
    if good.len() < 500 {
        return;
    }
    let keys = novelty::keys(entries);
    let mut best = None;
    for group in good.chunk_by(|a, b| b - a <= 200) {
        let (start, end) = (group[0], group[group.len() - 1] + K);
        if !(end <= primary.0 || start >= primary.1)
            || group.len() < 500
            || group.len() * 100 < 85 * (end - start - K + 1)
            || group.len() * 100 < 15 * good.len()
        {
            continue;
        }
        let Some(novel) = novelty::count(group, sequence, &keys) else {
            continue;
        };
        let score = (novel, group.len(), std::cmp::Reverse(start));
        if best.as_ref().is_none_or(|(prior, _, _)| score > *prior) {
            best = Some((score, start, end));
        }
    }
    if let Some((_, start, end)) = best {
        entries.push((
            format!(">ivanka_supported_island len={}", end - start),
            sequence[start..end].to_vec(),
        ));
    }
}

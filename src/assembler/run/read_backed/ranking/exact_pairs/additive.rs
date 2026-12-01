// If no pair strictly subsumes the old pair, preserve both old paths.
// A third comparable path must independently explain at least 15% of all
// distinct sampled pairs not explained by either retained path.
pub(super) fn additional(masks: &[u16], eligible: &[bool], old: [usize; 2]) -> Option<usize> {
    if masks.is_empty() {
        return None;
    }
    let old_mask = (1 << old[0]) | (1 << old[1]);
    (0..eligible.len())
        .filter(|&i| eligible[i] && old_mask & (1 << i) == 0)
        .filter_map(|i| {
            let gain = masks
                .iter()
                .filter(|&&m| m & old_mask == 0 && m & (1 << i) != 0)
                .count();
            (gain * 100 >= masks.len() * 15).then_some((gain, std::cmp::Reverse(i)))
        })
        .max()
        .map(|(_, std::cmp::Reverse(i))| i)
}

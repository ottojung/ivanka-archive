// Condition on assignable original pairs only when most pairs are assignable.
// This is an experimental abundance estimator, not a proof of abundance:
// placement success may differ by genome, read error and contig length.
pub(super) fn additional(
    masks: &[u16],
    compatible: &[u16],
    eligible: &[bool],
    primary: usize,
    slots: usize,
) -> Vec<usize> {
    let mut selected = 1u16 << primary;
    let mut result = Vec::new();
    if masks.is_empty() {
        return result;
    }
    let placed = masks.iter().filter(|&&mask| mask != 0).count();
    let denominator = if placed * 3 >= masks.len() * 2 {
        placed
    } else {
        masks.len()
    };
    while result.len() < slots {
        let next = (0..eligible.len())
            .filter(|&i| eligible[i] && selected & (1 << i) == 0)
            .filter_map(|i| {
                let count = masks
                    .iter()
                    .zip(compatible)
                    .filter(|&(&m, &c)| c & selected == 0 && m & (1 << i) != 0)
                    .count();
                (count * 100 >= denominator * 15).then_some((count, std::cmp::Reverse(i)))
            })
            .max();
        let Some((_, std::cmp::Reverse(i))) = next else {
            break;
        };
        selected |= 1 << i;
        result.push(i);
    }
    result
}

// Require distinct pair support for the already emitted sequence, too.
pub(super) fn primary_supported(masks: &[u16], primary: usize) -> bool {
    !masks.is_empty()
        && masks.iter().filter(|&&m| m == 1 << primary).count() * 100 >= masks.len() * 15
}

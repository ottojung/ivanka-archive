// Select additional paths explaining >=15% of explained distinct original
// pairs, not already explained by the primary or earlier paths. Require
// at least two thirds of all sampled distinct pairs to be explainable,
// so the denominator cannot collapse to a small unrepresentative subset.
pub(super) fn additional(
    masks: &[u16],
    eligible: &[bool],
    primary: usize,
    slots: usize,
    compatible: impl Fn(usize, u16) -> bool,
) -> Vec<usize> {
    let mut selected = 1u16 << primary;
    let mut result = Vec::new();
    let explained = masks.iter().filter(|&&m| m != 0).count();
    if explained == 0 || explained * 3 < masks.len() * 2 {
        return result;
    }
    while result.len() < slots {
        let next = (0..eligible.len())
            .filter(|&i| eligible[i] && selected & (1 << i) == 0 && compatible(i, selected))
            .filter_map(|i| {
                let count = masks
                    .iter()
                    .filter(|&&m| m & selected == 0 && m & (1 << i) != 0)
                    .count();
                (count >= 3 && count * 100 >= explained * 15)
                    .then_some((count, std::cmp::Reverse(i)))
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

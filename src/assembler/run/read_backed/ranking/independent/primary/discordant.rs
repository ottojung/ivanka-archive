//! Shared compatible fragments cannot discriminate competing paths.
pub(super) fn prefer(masks: &[u16], eligible: &[bool], lengths: &[usize], primary: usize) -> usize {
    let primary_bit = 1 << primary;
    let baseline = masks.iter().filter(|&&m| m & primary_bit != 0).count();
    let base_product = baseline as u128 * lengths[primary] as u128;
    if baseline == 0 {
        return primary;
    }
    (0..eligible.len())
        .filter(|&i| eligible[i] && lengths[i] < lengths[primary])
        .filter_map(|i| {
            let bit = 1 << i;
            let (mut support, mut wins, mut losses) = (0usize, 0usize, 0usize);
            for &mask in masks {
                let a = mask & bit != 0;
                let b = mask & primary_bit != 0;
                support += usize::from(a);
                wins += usize::from(a && !b);
                losses += usize::from(b && !a);
            }
            let product = support as u128 * lengths[i] as u128;
            // Preserve the established abundance floor and 5:4 margin,
            // applied to informative pairs rather than shared placements.
            // Also demand improved pair-supported breadth, not merely a
            // shorter path with fewer ambiguous positions.
            (support * 100 >= masks.len() * 15
                && wins > losses
                && wins * 4 >= losses * 5
                && product > base_product)
                .then_some((product, support, std::cmp::Reverse(i)))
        })
        .max()
        .map_or(primary, |(_, _, std::cmp::Reverse(i))| i)
}

#[cfg(test)]
mod tests;

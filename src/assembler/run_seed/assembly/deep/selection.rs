use std::collections::{HashMap, HashSet};

/// A previously attempted seed cannot consume the supplementary attempt budget.
pub(super) fn new_seeds(counts: &HashMap<u64, u32>, attempted: &HashSet<u64>) -> Vec<(u64, u32)> {
    let mut seeds = counts
        .iter()
        .filter(|(key, count)| **count >= 15 && !attempted.contains(key))
        .map(|(&key, &count)| (key, count))
        .collect::<Vec<_>>();
    seeds.sort_unstable_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    seeds
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn prior_high_depth_anchors_cannot_consume_rescue_slots() {
        let counts = HashMap::from([(1, 100), (2, 99), (3, 99), (4, 98), (5, 14)]);
        let attempted = HashSet::from([1, 2]);
        assert_eq!(
            new_seeds(&counts, &attempted)
                .into_iter()
                .take(2)
                .collect::<Vec<_>>(),
            vec![(3, 99), (4, 98)]
        );
    }
    #[test]
    fn preserve_depth_order_and_deterministic_ties() {
        let counts = HashMap::from([(9, 50), (7, 50), (2, 20), (1, 15), (3, 14)]);
        assert_eq!(
            new_seeds(&counts, &HashSet::new()),
            vec![(7, 50), (9, 50), (2, 20), (1, 15)]
        );
    }
}

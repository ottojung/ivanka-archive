//! Fixed-size systematic sample across the entire ordered pair stream.
const MAX_PAIRS: usize = 80_000;

/// Each of k equal-width strata contributes its midpoint. This neither
/// increases the old scan bound nor truncates the ordered stream at its
/// prefix. All pairs are used unchanged when there are <= MAX_PAIRS.
fn indices(total: usize, limit: usize) -> impl Iterator<Item = usize> {
    let count = total.min(limit);
    (0..count).map(move |i| {
        if count == total {
            i
        } else {
            // Divide before converting to usize: the result is < total.
            (((2 * i as u128 + 1) * total as u128) / (2 * count as u128)) as usize
        }
    })
}

pub(super) fn pairs(seqs: &[Vec<u8>]) -> impl Iterator<Item = &[Vec<u8>]> {
    indices(seqs.len() / 4, MAX_PAIRS).map(|i| &seqs[i * 4..i * 4 + 4])
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retains_all_pairs_below_bound() {
        assert_eq!(indices(0, 5).count(), 0);
        assert_eq!(indices(4, 5).collect::<Vec<_>>(), vec![0, 1, 2, 3]);
        assert_eq!(indices(5, 5).collect::<Vec<_>>(), vec![0, 1, 2, 3, 4]);
    }
    #[test]
    fn samples_midpoints_without_repeating_pairs() {
        assert_eq!(indices(10, 3).collect::<Vec<_>>(), vec![1, 5, 8]);
        for n in [80_001, 140_017, 1_000_000, usize::MAX] {
            let selected = indices(n, MAX_PAIRS).collect::<Vec<_>>();
            assert_eq!(selected.len(), MAX_PAIRS);
            assert!(selected.windows(2).all(|x| x[0] < x[1]));
            assert!(selected.last().unwrap() < &n);
            assert!(selected[0] <= n / MAX_PAIRS);
            assert!(n - selected.last().unwrap() <= n / MAX_PAIRS + 1);
        }
    }
    #[test]
    fn preserves_original_four_orientations_and_ignores_incomplete_tail() {
        let seqs = (0u8..13).map(|b| vec![b]).collect::<Vec<_>>();
        assert_eq!(
            pairs(&seqs).flatten().cloned().collect::<Vec<_>>(),
            seqs[..12]
        );
    }
}

use super::{index, STRIDE};

fn scan(keys: &[u64], floor: usize, end: usize) -> Option<(usize, usize)> {
    let mut best = None;
    for period in floor..end {
        let support = (0..keys.len() - period)
            .step_by(STRIDE)
            .filter(|&i| keys[i] != 0 && keys[i] == keys[i + period])
            .count()
            * STRIDE;
        if support >= 128 && best.is_none_or(|(_, s)| support > s) {
            best = Some((period, support));
        }
    }
    best
}

#[test]
fn indexed_support_matches_distance_scan() {
    // Sparse, dense, tied and unsupported repeated keys.
    for keys in [
        (0..256).collect::<Vec<u64>>(),
        (0..256).map(|i| i % 9).collect(),
        (0..256).map(|i| 1 + i % 8).collect(),
        vec![1; 256],
        vec![0; 256],
    ] {
        for (floor, end) in [(1, 128), (9, 200), (16, 16), (200, 240)] {
            assert_eq!(
                index::strongest(&keys, floor, end, |key| key != 0),
                scan(&keys, floor, end)
            );
        }
    }
}

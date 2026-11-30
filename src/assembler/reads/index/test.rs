mod generator;
mod ordering;
use super::{build_index, encode, INDEX_STEP, K};
use std::collections::HashMap;

#[test]
fn rolling_index_matches_full_windows() {
    for length in [30, 31, 32, 43, 44, 55, 251] {
        let seq = generator::sequence(length);
        let mut expected = HashMap::<u64, Vec<(u32, u16)>>::new();
        if seq.len() >= K {
            for pos in (0..=seq.len() - K).step_by(INDEX_STEP) {
                if let Some(k) = encode(&seq[pos..pos + K]) {
                    expected.entry(k).or_default().push((0, pos as u16));
                }
            }
            if !(seq.len() - K).is_multiple_of(INDEX_STEP) {
                if let Some(k) = encode(&seq[seq.len() - K..]) {
                    expected
                        .entry(k)
                        .or_default()
                        .push((0, (seq.len() - K) as u16));
                }
            }
        }
        let index = build_index(&[seq]);
        assert_eq!(index.len(), expected.len());
        let actual = expected
            .keys()
            .map(|key| {
                let hits = index
                    .get(key)
                    .unwrap()
                    .iter()
                    .map(|hit| (hit.read, hit.pos))
                    .collect::<Vec<_>>();
                (*key, hits)
            })
            .collect::<HashMap<_, _>>();
        assert_eq!(actual, expected, "length={length}");
        for hits in actual.values() {
            let mut unique = std::collections::HashSet::new();
            assert!(
                hits.iter().all(|hit| unique.insert(*hit)),
                "duplicate terminal hit, length={length}"
            );
        }
    }
}

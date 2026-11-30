use super::{scan, HitIndex, Ranges};
use std::collections::HashSet;

#[test]
fn narrow_and_wide_offsets_preserve_exact_hits() {
    let reads = vec![vec![b'A'; 88], vec![b'C'; 87], vec![b'A'; 31]];
    let narrow = HitIndex::with_limit(&reads, u32::MAX);
    let wide = HitIndex::with_limit(&reads, 1);
    assert!(matches!(narrow.ranges, Ranges::Narrow(_)));
    assert!(matches!(wide.ranges, Ranges::Wide(_)));
    let mut keys = HashSet::new();
    scan::scan(&reads, |key, _| {
        keys.insert(key);
    });
    assert_eq!(narrow.len(), wide.len());
    for key in keys {
        let values = |index: &HitIndex| {
            index
                .get(&key)
                .unwrap()
                .iter()
                .map(|h| (h.read, h.pos))
                .collect::<Vec<_>>()
        };
        assert_eq!(values(&narrow), values(&wide));
    }
}

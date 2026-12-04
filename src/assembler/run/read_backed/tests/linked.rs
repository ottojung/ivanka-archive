use super::{ranking, scoring};

#[test]
fn coherent_breadth_can_beat_more_scattered_support() {
    let contigs = vec![vec![b'A'; 1030], vec![b'C'; 1030]];
    let stats = scoring::Statistics {
        depth: vec![],
        pairs: vec![100, 100],
        coverage: vec![800, 750],
        linked_breadth: vec![400u128.pow(2) * 2, 750u128.pow(2)],
    };
    assert_eq!(ranking::best(&contigs, &stats), 1);
}

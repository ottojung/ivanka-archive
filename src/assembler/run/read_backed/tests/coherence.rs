use super::{ranking, scoring};

#[test]
fn coherent_pair_bonus_is_bounded_and_can_break_breadth_tradeoff() {
    let contigs = vec![vec![b'A'; 1030], vec![b'C'; 1030]];
    let mut stats = scoring::Statistics {
        depth: vec![],
        pairs: vec![100, 100],
        coverage: vec![800, 750],
        coherent_pairs: vec![0, 0],
    };
    assert_eq!(ranking::best(&contigs, &stats), 0);
    stats.coherent_pairs[1] = 100;
    assert_eq!(ranking::best(&contigs, &stats), 1);
}

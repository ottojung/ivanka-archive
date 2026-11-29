//! Phase-negative and clonal controls for the opt-in placement cap.
use super::{bounded::cap, Hits};

fn capped(pairs: &[(usize, usize)]) -> Vec<(usize, usize)> {
    let mut loci = Hits::new();
    loci.insert([0u8; 31], pairs.to_vec());
    cap(&mut loci);
    loci.remove(&[0u8; 31]).unwrap_or_default()
}

#[test]
fn default_rule_subset_is_preserved() {
    for n in 1..=8 {
        let pairs = (0..n).map(|i| (0, i)).collect::<Vec<_>>();
        assert_eq!(capped(&pairs), pairs);
    }
}

#[test]
fn shared_repeat_keeps_an_anchor_in_each_candidate() {
    let mut pairs = Vec::new();
    for candidate in 0..3 {
        for position in 0..5 {
            pairs.push((candidate, position));
        }
    }
    let kept = capped(&pairs);
    assert_eq!(kept.len(), 8);
    for candidate in 0..3 {
        assert!(kept.iter().any(|&(c, _)| c == candidate));
    }
}

#[test]
fn single_candidate_overlong_repeat_is_dropped() {
    let pairs = (0..9).map(|i| (0, i)).collect::<Vec<_>>();
    assert!(capped(&pairs).is_empty());
}

#[test]
fn clonal_candidates_remain_symmetric() {
    let pairs = vec![(0, 10), (0, 20), (1, 10), (1, 20)];
    let kept = capped(&pairs);
    assert_eq!(kept.iter().filter(|&&(c, _)| c == 0).count(), 2);
    assert_eq!(kept.iter().filter(|&&(c, _)| c == 1).count(), 2);
}

#[test]
fn phase_negative_unique_locus_is_unchanged() {
    let pairs = vec![(0, 7)];
    assert_eq!(capped(&pairs), pairs);
}

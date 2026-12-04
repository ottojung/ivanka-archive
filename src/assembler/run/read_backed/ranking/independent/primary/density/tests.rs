use super::better;

#[test]
fn bounded_length_reduction_preserves_complete_pair_support() {
    let check = |support, length, repeats, total| {
        better(
            1,
            0,
            &[1000, support],
            &[10000, length],
            &[500, repeats],
            total,
        )
    };
    assert!(check(980, 9000, 300, 3000));
    assert!(!check(900, 9000, 300, 3000));
    assert!(!check(980, 8000, 300, 3000));
    assert!(!check(980, 9900, 300, 3000));
    assert!(!check(980, 9000, 500, 3000));
    assert!(!check(980, 9000, 300, 10000));
}

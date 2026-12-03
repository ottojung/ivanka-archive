use super::merge;

#[test]
fn equally_long_distinct_placements_do_not_invent_a_join() {
    let left = [
        b"AAAAAAAAAAAAAAAA".as_slice(),
        b"GTCGTCGT",
        b"CCCCCCCCCCCCCCCC",
    ]
    .concat();
    let right = [
        b"CCCCCCCCCCCCCCCC".as_slice(),
        b"GATCGACT",
        b"AAAAAAAAAAAAAAAA",
    ]
    .concat();
    assert_eq!(merge(&left, Some(&right)), left);
}

#[test]
fn unique_longest_overlap_is_preserved() {
    let left = [b"ACGTCAGT".as_slice(), b"CCCCCCCCCCCCCCCC"].concat();
    let right = [b"CCCCCCCCCCCCCCCC".as_slice(), b"TGACGTCA"].concat();
    let expected = [left.as_slice(), &right[16..]].concat();
    assert_eq!(merge(&left, Some(&right)), expected);
}

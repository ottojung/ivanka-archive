use super::sequence;

#[test]
fn repeated_novel_keys_do_not_outvote_distinct_evidence() {
    use std::collections::HashSet;
    let repeated = vec![b'A'; 120];
    let diverse = sequence(60, 19);
    let mut represented = HashSet::new();
    let mut contigs = Vec::new();
    assert_eq!(
        super::super::represent::novel_count(&represented, &repeated),
        1
    );
    assert_eq!(
        super::super::super::additive::fill(
            &mut contigs,
            &mut represented,
            &[(repeated, 30), (diverse.clone(), 20)],
            1,
        ),
        1
    );
    assert_eq!(contigs, vec![diverse]);
}

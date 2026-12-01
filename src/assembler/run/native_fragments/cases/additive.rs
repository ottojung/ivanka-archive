use super::{reads, repeated_fragment, sequence};

#[test]
fn additive_fill_uses_only_free_slots() {
    let a = sequence(60, 2);
    let b = sequence(60, 3);
    let mut covered = sequence(120, 1);
    covered.extend_from_slice(&a[..50]);
    let mut contigs = vec![covered.clone()];
    let mut data = reads();
    data.seqs = repeated_fragment(&a, 30);
    data.seqs.extend(repeated_fragment(&b, 16));
    assert_eq!(
        super::super::retain(&mut contigs, &data, 16, None, 1).unwrap(),
        2
    );
    assert_eq!(contigs[0], covered);
    assert_eq!(contigs[1], b);
    assert_eq!(contigs[2], a);
}

#[test]
fn additive_fill_respects_cap() {
    let a = sequence(60, 4);
    let b = sequence(60, 5);
    let mut data = reads();
    data.seqs = repeated_fragment(&a, 20);
    data.seqs.extend(repeated_fragment(&b, 20));
    let mut contigs = vec![sequence(120, 1)];
    assert_eq!(
        super::super::retain(&mut contigs, &data, 2, None, 1).unwrap(),
        1
    );
    assert_eq!(contigs.len(), 2);
}

#[test]
fn disjoint_priority_uses_distinct_breadth_before_support() {
    let short = sequence(60, 20);
    let long = sequence(100, 21);
    let mut data = reads();
    data.seqs = repeated_fragment(&short, 30);
    data.seqs.extend(repeated_fragment(&long, 16));
    let mut contigs = vec![sequence(120, 1)];
    assert_eq!(
        super::super::retain(&mut contigs, &data, 2, None, 1).unwrap(),
        1
    );
    assert_eq!(contigs[1], long);
}

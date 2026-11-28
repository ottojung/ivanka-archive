use super::support::{rc, reads, sequence};
use super::{count, index};

#[test]
fn ambiguity_is_local_to_the_candidate() {
    let a = sequence(1200, 59);
    let mut b = a.clone();
    b[800..880].copy_from_slice(&a[100..180]);
    let first = a[100..180].to_vec();
    let second = rc(&a[500..580]);
    let contigs = vec![a, b];
    let stats = count(
        &contigs,
        &reads(&[(first, second)]),
        &index::build(&contigs),
    );
    assert_eq!(stats.pairs, vec![1, 1]);
    assert_eq!(stats.spans[0].len(), 1);
    assert!(stats.spans[1].is_empty());
}

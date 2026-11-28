use super::support::{rc, reads, sequence};
use super::{count, index, scan, K};

#[test]
fn distant_same_mate_placements_do_not_span_junction() {
    let a = sequence(1200, 37);
    let mut b = a.clone();
    b[800..880].copy_from_slice(&a[100..180]);
    let contigs = vec![b];
    let first = a[100..180].to_vec();
    let second = rc(&a[500..580]);
    let hits = index::build(&contigs);
    let ((matched, exclusive), ambiguous) = scan::pair_loci(&hits, &first, &second);
    assert_eq!(ambiguous, 1);
    let stats = count(&contigs, &reads(&[(first, second)]), &hits);
    assert!(stats.spans[0].is_empty());
    assert_eq!(stats.pairs, vec![1]);
    assert_eq!(stats.pair_masks, vec![1]);
    assert_eq!(stats.exclusive_masks, vec![1]);
    assert!(exclusive[&0].len() >= 2);
    assert_eq!(
        stats.depth[0].iter().sum::<u32>() as usize,
        matched[&0].len()
    );
}

#[test]
fn separated_unambiguous_mates_still_span() {
    let a = sequence(3200, 47);
    let first = a[100..180].to_vec();
    let second = rc(&a[2600..2680]);
    let contigs = vec![a];
    let stats = count(
        &contigs,
        &reads(&[(first, second)]),
        &index::build(&contigs),
    );
    assert_eq!(stats.spans[0], vec![(100, 2680 - K)]);
}

use super::{evidence, recover_entries, Reads};
mod fixture;
use fixture::{library, path};
#[test]
fn only_distinct_agreeing_pair_witnesses_extend_intact_reopened_path() {
    let seq = path(713, 200);
    let tail = path(918, 16);
    let reads = library(&seq, &tail, 0);
    assert_eq!(evidence::next(&seq, &reads).unwrap().as_slice(), tail);
    let entries = vec![("header".into(), seq.clone())];
    assert_eq!(
        recover_entries(entries.clone(), false, &seq, &reads, 216, false),
        entries
    );
    assert_eq!(
        recover_entries(entries.clone(), true, &seq, &reads, 215, false),
        entries
    );
    assert_eq!(
        recover_entries(entries, true, &seq, &reads, 216, false)[0].1,
        [seq.clone(), tail.clone()].concat()
    );
    assert!(evidence::next(&seq, &library(&seq, &tail, 1)).is_none());
    assert!(evidence::next(&seq, &library(&seq, &tail, 2)).is_none());
}

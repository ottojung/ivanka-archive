use super::{evidence, ordinary, recover_entries, recover_ordinary_entries, Reads};
pub(super) mod fixture;
use fixture::{library, path};
#[test]
fn only_distinct_agreeing_pair_witnesses_extend_intact_reopened_path() {
    let seq = path(713, 200);
    let tail = path(918, 16);
    let reads = library(&seq, &tail, 0);
    assert_eq!(evidence::next(&seq, &reads).unwrap().as_slice(), tail);
    let entries = vec![("header".into(), seq.clone())];
    assert_eq!(
        recover_entries(entries.clone(), false, &seq, &reads, 216),
        entries
    );
    assert_eq!(
        recover_entries(entries.clone(), true, &seq, &reads, 215),
        entries
    );
    assert_eq!(
        recover_entries(entries, true, &seq, &reads, 216)[0].1,
        [seq.clone(), tail.clone()].concat()
    );
    assert!(evidence::next(&seq, &library(&seq, &tail, 1)).is_none());
    assert!(evidence::next(&seq, &library(&seq, &tail, 2)).is_none());
}

mod ordinary_cases;
use fixture::library_count;

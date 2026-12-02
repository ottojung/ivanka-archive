use super::{library_count, ordinary, path, recover_ordinary_entries};
#[test]
fn ordinary_completion_requires_full_intact_path_and_robust_pair_witness() {
    let seq = path(713, 200);
    let tail = path(918, 16);
    let reads = library_count(&seq, &tail, 0, 6);
    let entries = vec![(">path len=200".into(), seq.clone())];
    let result = recover_ordinary_entries(entries.clone(), &seq, &reads);
    assert_eq!(result[0].0, ">path len=216");
    assert_eq!(result[0].1, [seq.clone(), tail.clone()].concat());
    let duplicate = library_count(&seq, &tail, 1, 6);
    assert_eq!(
        recover_ordinary_entries(entries.clone(), &seq, &duplicate),
        entries
    );
    let conflict = library_count(&seq, &tail, 2, 6);
    assert_eq!(
        recover_ordinary_entries(entries.clone(), &seq, &conflict),
        entries
    );
    let clipped = vec![("clipped".into(), seq[1..].to_vec())];
    assert_eq!(
        recover_ordinary_entries(clipped.clone(), &seq, &reads),
        clipped
    );
}

#[test]
fn an_exact_revisited_junction_is_not_an_extension() {
    let seq = path(521, 200);
    let mut repeated = seq.clone();
    repeated.extend_from_slice(&seq[..30]);
    let tail = seq[30..46].try_into().unwrap();
    assert!(!ordinary::test_novel(&repeated, &tail));
    let mut different: [u8; 16] = path(812, 16).try_into().unwrap();
    different[0] = if seq[30] == b'A' { b'C' } else { b'A' };
    assert!(ordinary::test_novel(&repeated, &different));
}

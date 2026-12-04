use super::island;

fn fixture() -> Vec<u8> {
    let mut state = 41u64;
    (0..6500)
        .map(|_| {
            state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
            b"ACGT"[(state >> 62) as usize]
        })
        .collect()
}

#[test]
fn retain_novel_secondary_island_without_changing_primary() {
    let seq = fixture();
    let mut depth = vec![0; seq.len() - 30];
    depth[900..2100].fill(10);
    depth[3700..5700].fill(6);
    let primary = island::bounds(&seq, &depth);
    let original = vec![(">primary".to_owned(), seq[primary.0..primary.1].to_vec())];
    let mut entries = original.clone();
    island::append(&mut entries, &seq, &depth, primary, true);
    assert_eq!(entries.len(), 2);
    assert_eq!(entries[0], original[0]);
    assert_eq!(entries[1].1, seq[900..2130]);
}

#[test]
fn repeated_or_small_islands_are_not_new_evidence() {
    let seq = vec![b'A'; 6500];
    let mut depth = vec![0; 6470];
    depth[900..2100].fill(10);
    depth[3700..5700].fill(6);
    let primary = island::bounds(&seq, &depth);
    let mut entries = vec![(">primary".to_owned(), seq[primary.0..primary.1].to_vec())];
    island::append(&mut entries, &seq, &depth, primary, true);
    assert_eq!(entries.len(), 1);
}

mod limits;

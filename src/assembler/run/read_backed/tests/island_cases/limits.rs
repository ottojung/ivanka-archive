use super::{fixture, island};

#[test]
fn no_append_on_repaired_path_or_exhausted_cap() {
    let seq = fixture();
    let mut depth = vec![0; seq.len() - 30];
    depth[900..2100].fill(10);
    depth[3700..5700].fill(6);
    let primary = island::bounds(&seq, &depth);
    let one = (">primary".to_owned(), seq[primary.0..primary.1].to_vec());
    let mut entries = vec![one.clone()];
    island::append(&mut entries, &seq, &depth, primary, false);
    assert_eq!(entries.len(), 1);
    let mut entries = vec![one; 16];
    island::append(&mut entries, &seq, &depth, primary, true);
    assert_eq!(entries.len(), 16);
}

#[test]
fn no_append_for_island_intersecting_original_output() {
    let seq = fixture();
    let mut depth = vec![0; seq.len() - 30];
    depth[900..2100].fill(10);
    depth[3700..5700].fill(6);
    let primary = (2000, 6500);
    let mut entries = vec![(">primary".to_owned(), seq[primary.0..primary.1].to_vec())];
    island::append(&mut entries, &seq, &depth, primary, true);
    assert_eq!(entries.len(), 1);
}

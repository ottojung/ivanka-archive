use super::{from_sequences, output, scoring::Statistics, K};

#[test]
fn emitted_header_reports_the_trimmed_sequence_length() {
    let prefix = vec![b'A'; 350];
    let middle = vec![b'C'; 1800];
    let tail = vec![b'G'; 350];
    let contig = [
        prefix.as_slice(),
        middle.as_slice(),
        prefix.as_slice(),
        tail.as_slice(),
    ]
    .concat();
    let original = contig.len();
    let offset = prefix.len() + middle.len();
    // Reads support both internal-copy boundaries, not the terminal junction.
    let reads = from_sequences(vec![
        contig[offset - 60..offset + 60].to_vec(),
        contig[offset + prefix.len() - 60..offset + prefix.len() + 60].to_vec(),
    ]);
    let covered = original - K + 1;
    let statistics = Statistics {
        depth: vec![vec![8; covered]],
        pairs: vec![40],
        coverage: vec![covered],
        pair_masks: vec![1; 40],
        spans: vec![vec![]],
    };
    let parts = output::component(&[contig], &reads, &statistics, 0);
    assert_eq!(parts.len(), 1);
    assert_eq!(parts[0].1.len(), original - prefix.len());
    assert!(parts[0].0.contains(&format!("len={}", parts[0].1.len())));
    assert!(!parts[0].0.contains(&format!("len={original}")));
}

use super::{build_index, encode, INDEX_STEP, K};

#[test]
fn repeated_keys_preserve_read_and_position_order() {
    let mut mixed = vec![b'A'; 89];
    mixed[35] = b'N';
    let seqs = vec![vec![b'A'; 55], mixed, vec![b'C'; 31], vec![b'A'; 43]];
    let key = encode(&[b'A'; K]).unwrap();
    let expected: Vec<_> = seqs
        .iter()
        .enumerate()
        .flat_map(|(read, seq)| {
            let last = seq.len() - K;
            let mut positions: Vec<_> = (0..=last).step_by(INDEX_STEP).collect();
            if !last.is_multiple_of(INDEX_STEP) {
                positions.push(last);
            }
            positions.into_iter().filter_map(move |pos| {
                (encode(&seq[pos..pos + K]) == Some(key)).then_some((read as u32, pos as u16))
            })
        })
        .collect();
    let index = build_index(&seqs);
    let actual: Vec<_> = index
        .get(&key)
        .unwrap()
        .iter()
        .map(|hit| (hit.read, hit.pos))
        .collect();
    assert_eq!(actual, expected);
    assert!(index.get(&encode(&[b'T'; K]).unwrap()).is_none());
    assert_eq!(build_index(&[]).len(), 0);
}

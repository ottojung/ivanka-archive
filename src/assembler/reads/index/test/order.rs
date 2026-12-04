use super::{build_index, encode, generator, HashMap, INDEX_STEP, K};

#[test]
fn arena_preserves_every_bucket_order_across_reads() {
    let reads = vec![
        vec![b'A'; 43],
        generator::sequence(251),
        vec![b'A'; 44],
        vec![b'N'; 65],
        generator::sequence(251),
        vec![b'T'; 30],
        vec![b'A'; 65536],
    ];
    let mut expected = HashMap::<u64, Vec<(u32, u16)>>::new();
    for (read, seq) in reads.iter().enumerate() {
        if seq.len() < K || seq.len() > u16::MAX as usize {
            continue;
        }
        let terminal = seq.len() - K;
        for pos in 0..=terminal {
            if pos % INDEX_STEP != 0 && pos != terminal {
                continue;
            }
            if let Some(key) = encode(&seq[pos..pos + K]) {
                expected
                    .entry(key)
                    .or_default()
                    .push((read as u32, pos as u16));
            }
        }
    }
    let actual = build_index(&reads);
    assert_eq!(actual.len(), expected.len());
    for (key, ordered) in expected {
        let hits = actual.get(&key).unwrap();
        assert_eq!(
            hits.iter().map(|h| (h.read, h.pos)).collect::<Vec<_>>(),
            ordered
        );
    }
}

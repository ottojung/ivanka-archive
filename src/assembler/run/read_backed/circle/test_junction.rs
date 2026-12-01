use super::breakpoint;

#[test]
fn one_long_unsupported_junction_has_a_bounded_cut() {
    let core = vec![b'A'; 5500];
    let mut scanned = 0;
    let found = breakpoint::locate(&core, |_| {
        let n = scanned;
        scanned += 1;
        !(2200..2403).contains(&n)
    });
    assert_eq!(found, Some(2364));
    let mut scanned = 0;
    assert_eq!(
        breakpoint::locate(&core, |_| {
            let n = scanned;
            scanned += 1;
            !(2200..2500).contains(&n)
        }),
        None
    );
}

#[test]
fn period_presentation_is_additive_and_bounded() {
    use super::{period, rolling_canonical_kmers, Reads};
    let mut state = 23u64;
    let mut path = (0..9000)
        .map(|_| {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            b"ACGT"[(state & 3) as usize]
        })
        .collect::<Vec<_>>();
    path.extend_from_within(..5000);
    let reads = Reads {
        seqs: vec![],
        index: Default::default(),
        seed_counts: rolling_canonical_kmers(&path).map(|k| (k, 10)).collect(),
        max_read_len: 160,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    };
    let mut out = vec![("primary".into(), path.clone())];
    period::emit(&mut out, &reads);
    assert_eq!(out[0].1, path);
    assert_eq!(out.len(), 3);
    assert!(out[1..]
        .iter()
        .all(|(_, p)| path.windows(p.len()).any(|w| w == p)));
}

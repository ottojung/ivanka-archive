use super::{build, cap, key, K};
mod oracle;
use oracle::{legacy, reverse, sequence};

#[test]
fn compact_index_matches_oriented_local_cap_oracle() {
    for n in 1..24 {
        let a = sequence(240, n);
        let mut b = reverse(&a);
        b[40] = b'N';
        let word = a[11..42].to_vec();
        let mut contigs = vec![a, b, sequence(175, n + 1), word.repeat(12)];
        contigs.extend(std::iter::repeat_n(word, n as usize));
        let old = legacy(&contigs);
        let new = build(&contigs);
        assert_eq!(new.len() * 2, old.len());
        for seq in &contigs {
            for w in seq.windows(K) {
                assert_eq!(key(w).and_then(|k| new.get(&k)), old.get(w));
                let rc = reverse(w);
                assert_eq!(key(&rc).and_then(|k| new.get(&k)), old.get(&rc));
            }
        }
    }
}

#[test]
fn over_cap_group_never_resets_or_erases_earlier_and_later_groups() {
    let mut loci = Vec::new();
    for (candidate, count) in [8, 10000, 1, 9, 8, 32].into_iter().enumerate() {
        for pos in 0..count {
            cap::push(&mut loci, candidate, pos);
            assert!(loci.len() <= 8 * (candidate + 1));
        }
    }
    assert!(cap::finish(&mut loci));
    let expected: Vec<_> = (0..8)
        .map(|p| (0, p))
        .chain([(2, 0)])
        .chain((0..8).map(|p| (4, p)))
        .collect();
    assert_eq!(loci, expected);
    assert!(build(&[vec![b'A'; 10000]]).is_empty());
}

#[test]
fn invalid_windows_have_no_key() {
    assert_eq!(key(&[b'A'; K - 1]), None);
    assert_eq!(key(&[b'N'; K]), None);
    assert_eq!(key(&[b'A'; K + 1]), None);
    assert!(build(&[vec![b'N'; K + 2]]).is_empty());
}

use super::{build, key, K};
use std::collections::HashMap;

mod oracle;
use oracle::{legacy, reverse, sequence};

#[test]
fn canonical_index_matches_both_legacy_orientations() {
    for n in 1..24 {
        let a = sequence(240, n);
        let mut b = reverse(&a);
        b[40] = b'N';
        let mut contigs = vec![a.clone(), b, sequence(175, n + 1)];
        contigs.extend(std::iter::repeat_n(a[11..42].to_vec(), n as usize));
        let old = legacy(&contigs);
        let new = build(&contigs);
        assert_eq!(new.len() * 2, old.len());
        for seq in &contigs {
            for w in seq.windows(K) {
                assert_eq!(key(w).and_then(|k| new.get(&k)), old.get(w));
                let reverse = reverse(w);
                assert_eq!(key(&reverse).and_then(|k| new.get(&k)), old.get(&reverse));
            }
        }
    }
}

#[test]
fn cap_does_not_reset_after_overflow() {
    let word = sequence(K, 47);
    for n in 0..25 {
        let contigs = std::iter::repeat_n(word.clone(), n).collect::<Vec<_>>();
        let got = build(&contigs);
        assert_eq!(
            got.get(&key(&word).unwrap()).map(Vec::len),
            (1..=8).contains(&n).then_some(n)
        );
    }
}

#[test]
fn ambiguous_and_short_words_have_no_key() {
    assert_eq!(key(&[b'A'; K - 1]), None);
    assert_eq!(key(&[b'N'; K]), None);
    assert_eq!(key(&[b'A'; K + 1]), None);
    assert!(build(&[vec![b'N'; K + 2]]).is_empty());
}

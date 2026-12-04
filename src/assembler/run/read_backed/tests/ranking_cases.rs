use super::{index, ranking, scoring};

#[test]
fn breadth_pair_support_beats_short_count_bias() {
    let contigs = vec![vec![b'A'; 1150], vec![b'C'; 440]];
    let stats = scoring::Statistics {
        depth: vec![],
        pairs: vec![410, 578],
        coverage: vec![1116, 420],
        linked_breadth: vec![1116u128.pow(2), 420u128.pow(2)],
    };
    assert_eq!(ranking::best(&contigs, &stats), 0);
}

#[test]
fn narrow_dense_contig_can_beat_long_unsupported_extension() {
    let contigs = vec![vec![b'A'; 5651], vec![b'C'; 4033]];
    let stats = scoring::Statistics {
        depth: vec![],
        pairs: vec![8416, 3191],
        coverage: vec![466, 1220],
        linked_breadth: vec![466u128.pow(2), 1220u128.pow(2)],
    };
    assert_eq!(ranking::best(&contigs, &stats), 1);
}

#[test]
fn repetitive_kmers_cannot_inflate_original_pair_evidence() {
    let hits = index::build(&[vec![b'A'; 1000]]);
    assert!(!hits.contains_key(&[b'A'; 31]));
}

#[test]
fn shared_keys_do_not_erase_evidence_from_alternative_paths() {
    let mut contigs = vec![vec![b'A'; 31]; 16];
    // This candidate has too many within-path repeats. Its ambiguity
    // cannot suppress the unique position in any of the other 16.
    contigs.push(vec![b'A'; 100]);
    let hits = index::build(&contigs);
    let expected = (0..16).map(|candidate| (candidate, 0)).collect::<Vec<_>>();
    assert_eq!(hits.get(&[b'A'; 31]), Some(&expected));
    assert_eq!(hits.get(&[b'T'; 31]), Some(&expected));
}

#[test]
fn eight_positions_within_path_remain_nine_are_removed() {
    let hits = index::build(&[vec![b'C'; 38], vec![b'C'; 39]]);
    let expected = (0..8).map(|pos| (0, pos)).collect::<Vec<_>>();
    assert_eq!(hits.get(&[b'C'; 31]), Some(&expected));
    assert_eq!(hits.get(&[b'G'; 31]), Some(&expected));
}

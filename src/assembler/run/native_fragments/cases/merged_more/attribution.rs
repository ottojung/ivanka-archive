use super::{fixtures, reads, sequence};

#[test]
fn one_join_witness_cannot_inherit_forty_marginal_read_votes() {
    let fragment = sequence(270, 17);
    let read = fragment[..150].to_vec();
    let mut data = fixtures::paired_library(&fragment, 1);
    fixtures::add(&mut data, &read, 400, 40);
    let ranked = super::super::super::support::ranked(&data);
    assert_eq!(ranked, vec![(read, 41)]);
}

#[test]
fn independently_witnessed_join_receives_actual_local_votes() {
    let fragment = sequence(270, 31);
    let read = fragment[..150].to_vec();
    let mut data = reads();
    for start in 90..110 {
        data.seqs.extend([
            read.clone(),
            fixtures::rc(&read),
            fragment[start..].to_vec(),
            fixtures::rc(&fragment[start..]),
        ]);
    }
    let ranked = super::super::super::support::ranked(&data);
    assert!(ranked.contains(&(fragment.clone(), 20)));
    assert!(ranked.contains(&(read, 20)));
}

#[test]
fn weak_reverse_strand_tail_does_not_inherit_anchor_votes() {
    let fragment = sequence(270, 9);
    let read = fragment[..150].to_vec();
    let mate = fixtures::rc(&fragment[120..]);
    let mut data = reads();
    for n in 0..20 {
        let mut altered = mate.clone();
        if n > 0 {
            altered[n] = if altered[n] == b'A' { b'C' } else { b'A' };
        }
        data.seqs.extend([
            read.clone(),
            fixtures::rc(&read),
            altered.clone(),
            fixtures::rc(&altered),
        ]);
    }
    assert_eq!(
        super::super::super::support::ranked(&data),
        vec![(read, 20)]
    );
}

use super::{rc, reads, sequence, verified, HashSet};

#[test]
fn a_unique_pair_witness_and_local_pair_support_allow_consolidation() {
    let fragment = sequence(270, 17);
    let first = fragment[..150].to_vec();
    let last = fragment[120..].to_vec();
    let mut data = reads();
    for i in 0..81 {
        let mut mate = last.clone();
        if i != 0 {
            let pos = 29 + i;
            mate[pos] = if mate[pos] == b'A' { b'C' } else { b'A' };
        }
        data.seqs
            .extend([first.clone(), rc(&first), mate.clone(), rc(&mate)]);
    }
    let mut contigs = vec![first, last];
    verified(
        &mut contigs,
        &mut HashSet::new(),
        &[(fragment.clone(), 81)],
        0,
        &data,
    );
    assert_eq!(contigs, vec![fragment]);
}

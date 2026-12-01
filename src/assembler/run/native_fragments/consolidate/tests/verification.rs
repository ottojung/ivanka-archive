use super::{rc, reads, sequence, verified, HashSet};

#[test]
fn marginal_anchor_votes_do_not_support_a_weak_mate_tail() {
    let fragment = sequence(270, 17);
    let first = fragment[..150].to_vec();
    let last = fragment[120..].to_vec();
    let mut data = reads();
    for i in 0..40 {
        let mate = if i == 0 {
            last.clone()
        } else {
            sequence(150, 300 + i)
        };
        data.seqs
            .extend([first.clone(), rc(&first), mate.clone(), rc(&mate)]);
    }
    let old = vec![first, last];
    let mut contigs = old.clone();
    verified(
        &mut contigs,
        &mut HashSet::new(),
        &[(fragment, 40)],
        0,
        &data,
    );
    assert_eq!(contigs, old);
}

mod supported;

use super::rc;
use super::{apply, sequence, HashSet};
#[test]
fn mixed_strands_cannot_displace_old_byte_sequences() {
    let s = sequence(270, 17);
    let a = s[..150].to_vec();
    let b = rc(&s[120..]);
    let mut paths = vec![a, b];
    let old = paths.clone();
    let mut represented = HashSet::new();
    apply(&mut paths, &mut represented, &[(s, 20)], 0);
    assert_eq!(paths, old);
}

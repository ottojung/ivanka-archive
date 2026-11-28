//! Falsifiable controls for read-blind divergent-path separation.

use super::fixtures::{diverge, genome};
use super::separation::boundary;

#[test]
fn pure_duplicate_is_not_split() {
    let copy = genome(4000, 71);
    let mut contig = copy.clone();
    contig.extend_from_slice(&copy);
    let depth = vec![8u32; contig.len()];
    assert!(boundary(&contig, &depth).is_none());
}

#[test]
fn divergent_traversal_with_private_support_is_separated_losslessly() {
    let copy = genome(4000, 73);
    let mut contig = copy.clone();
    contig.extend_from_slice(&diverge(&copy, 8, 79));
    contig.extend_from_slice(&genome(1500, 83));
    let depth = vec![8u32; contig.len()];
    let split = boundary(&contig, &depth).expect("divergent path separated");
    assert!(split >= 1500 && split + 1500 <= contig.len());
    let mut joined = contig[..split].to_vec();
    joined.extend_from_slice(&contig[split..]);
    assert_eq!(joined, contig);
}

#[test]
fn clonal_short_repeat_is_not_split() {
    let mut contig = genome(5000, 89);
    let repeat = genome(150, 97);
    contig.extend_from_slice(&repeat);
    contig.extend_from_slice(&repeat);
    assert!(boundary(&contig, &vec![8u32; contig.len()]).is_none());
}

#[test]
fn unique_contig_is_not_split() {
    let contig = genome(6000, 101);
    assert!(boundary(&contig, &vec![8u32; contig.len()]).is_none());
}

use super::*;

#[test]
fn inward_geometry_is_strand_symmetric_and_bounded() {
    let f = Placement {
        start: 20,
        forward: true,
    };
    let r = Placement {
        start: 100,
        forward: false,
    };
    assert!(inward(f, r, [100, 100], 250));
    assert!(inward(r, f, [100, 100], 250));
    assert!(!inward(f, f, [100, 100], 250));
    assert!(!inward(f, r, [100, 100], 150));
    assert!(!inward(Placement { start: -1, ..f }, r, [100, 100], 250));
    assert!(!inward(Placement { start: 900, ..r }, f, [100, 100], 1200));
    assert!(!inward(Placement { start: 300, ..f }, r, [100, 100], 500));
}

#[test]
fn mate_needs_two_nonoverlapping_consistent_unique_anchors() {
    let seq = b"ACGTTGCAAGATCTGACTTAGCGGACTACATGCGTACCCGATTATGACTGGGCCATGCGTCTGGTGATCG";
    let mut a = Anchors::default();
    a.add(seq, seq, 0, 0);
    assert!(a.resolved().is_none());
    a.add(seq, seq, 30, 30);
    assert!(a.resolved().is_none());
    a.add(seq, seq, 32, 32);
    assert_eq!(
        a.resolved(),
        Some(Placement {
            start: 0,
            forward: true
        })
    );
    a.add(seq, seq, 34, 33);
    assert!(a.resolved().is_none());
}

//! Diagnostic counts only; never alter selection.
use super::Statistics;

pub(super) fn eligibility(
    contigs: &[Vec<u8>],
    stats: &Statistics,
    eligible: &[bool],
    primary: usize,
) {
    for (i, seq) in contigs.iter().enumerate() {
        eprintln!(
            "IVANKA_INDEPENDENT_ELIGIBILITY component={i} len={} covered={} eligible={} primary={}",
            seq.len(),
            stats.coverage[i],
            eligible[i],
            i == primary
        );
    }
}

pub(super) fn support(masks: &[u16], eligible: &[bool], primary: usize) {
    let mut counts = [0usize; 16];
    let mut exclusive = [0usize; 16];
    let mut not_primary = [0usize; 16];
    let mut unmapped = 0;
    for &mask in masks {
        if mask == 0 {
            unmapped += 1;
        }
        for (i, _) in eligible.iter().enumerate() {
            let bit = 1u16 << i;
            if mask & bit == 0 {
                continue;
            }
            counts[i] += 1;
            exclusive[i] += usize::from(mask == bit);
            not_primary[i] += usize::from(mask & (1u16 << primary) == 0);
        }
    }
    eprintln!(
        "IVANKA_INDEPENDENT_TOTAL distinct={} unplaced={unmapped}",
        masks.len()
    );
    for (i, &yes) in eligible.iter().enumerate() {
        if yes {
            eprintln!(
                "IVANKA_INDEPENDENT_SUPPORT component={i} any={} exclusive={} not_primary={}",
                counts[i], exclusive[i], not_primary[i]
            );
        }
    }
}

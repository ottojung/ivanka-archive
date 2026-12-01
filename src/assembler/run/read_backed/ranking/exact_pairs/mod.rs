//! Conservative replacement of two selected paths by a pair with strictly
//! better original-fragment evidence. No sequence is extended or invented.
mod additive;
#[cfg(test)]
mod additive_tests;
mod choice;
mod evidence;
mod placement;
#[cfg(test)]
mod tests;

use super::{encode, Reads, Statistics, K};

pub(in super::super) fn improve(
    contigs: &[Vec<u8>],
    reads: &Reads,
    stats: &Statistics,
    selected: &[usize],
) -> Option<Vec<usize>> {
    if selected.len() != 2 || contigs.len() < 3 || contigs.len() > 16 {
        return None;
    }
    // Compare only whole paths with comparable lengths and broad coverage.
    let longest = selected.iter().map(|&i| contigs[i].len()).max()?;
    let eligible: Vec<_> = contigs
        .iter()
        .enumerate()
        .map(|(i, s)| {
            s.len() >= 2 * K
                && s.len() * 10 >= longest * 9
                && s.len() * 9 <= longest * 10
                && stats.coverage[i] * 5 >= (s.len() - K + 1) * 4
        })
        .collect();
    if selected.iter().any(|&i| !eligible[i]) {
        return None;
    }
    let masks = evidence::masks(contigs, reads, &eligible);
    let old = [selected[0], selected[1]];
    if let Some(replacement) = choice::best(&masks, &eligible, old) {
        eprintln!("IVANKA_EXACT_PAIR_SUPERSET old={selected:?} replacement={replacement:?}");
        return Some(replacement.to_vec());
    }
    let extra = additive::additional(&masks, &eligible, old)?;
    eprintln!("IVANKA_EXACT_PAIR_ADDITIVE old={selected:?} extra={extra}");
    Some(vec![old[0], old[1], extra])
}

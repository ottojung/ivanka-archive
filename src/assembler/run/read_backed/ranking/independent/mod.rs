//! Retain independently witnessed paths without inferring shared genome membership.
mod choice;
mod evidence;
#[cfg(test)]
mod identity_tests;
mod placement;
mod primary;
pub(in super::super) use primary::prefer;
mod report;
#[cfg(test)]
mod tests;
use super::{encode, Entry, Reads, Statistics, K};

pub(in super::super) fn append(
    output: &mut Vec<Entry>,
    contigs: &[Vec<u8>],
    reads: &Reads,
    stats: &Statistics,
    primary: usize,
) {
    if contigs.len() < 2 || contigs.len() > 16 || output.len() != 1 {
        return;
    }
    let eligible = contigs
        .iter()
        .enumerate()
        .map(|(i, seq)| {
            i == primary || (seq.len() >= 500 && stats.coverage[i] * 5 >= (seq.len() - K + 1) * 4)
        })
        .collect::<Vec<_>>();
    report::eligibility(contigs, stats, &eligible, primary);
    if eligible.iter().filter(|&&yes| yes).count() < 2 {
        return;
    }
    let masks = evidence::masks(contigs, reads, &eligible, Some((primary, &output[0].1)));
    report::support(&masks, &eligible, primary);
    if !choice::primary_supported(&masks, primary) {
        return;
    }
    for index in choice::additional(&masks, &eligible, primary, 16 - output.len()) {
        let seq = &contigs[index];
        eprintln!(
            "IVANKA_INDEPENDENT_CONDITIONED_PAIR component={index} len={}",
            seq.len()
        );
        output.push((
            format!(">ivanka_{} len={}", index + 1, seq.len()),
            seq.clone(),
        ));
    }
}

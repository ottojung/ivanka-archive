//! Add only independently explained original sequence pairs; preserve primary output.
#[cfg(test)]
mod append_tests;
mod choice;
mod compatibility;
mod evidence;
#[cfg(test)]
mod identity_tests;
mod placement;
mod scope;
#[cfg(test)]
mod tests;
#[cfg(test)]
mod threshold_tests;
use super::{encode, rolling_canonical_kmers, Entry, Reads, Statistics, K};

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
    let (keys, eligible) = scope::eligible(contigs, &output[0].1, stats, primary);
    if eligible.iter().filter(|&&yes| yes).count() < 2 {
        return;
    }
    let masks = evidence::masks(contigs, reads, &eligible, Some((primary, &output[0].1)));
    if !choice::primary_supported(&masks, primary) {
        return;
    }
    for index in choice::additional(
        &masks,
        &eligible,
        primary,
        16 - output.len(),
        |i, selected| compatibility::Keys::disjoint_from_selected(&keys, i, selected),
    ) {
        let seq = &contigs[index];
        eprintln!(
            "IVANKA_DISJOINT_EXACT_PAIR component={index} len={}",
            seq.len()
        );
        output.push((
            format!(">ivanka_{} len={}", index + 1, seq.len()),
            seq.clone(),
        ));
    }
}

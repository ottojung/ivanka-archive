//! Add only independently explained original sequence pairs; preserve primary output.
mod choice;
mod evidence;
#[cfg(test)]
mod identity_tests;
mod placement;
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
    if contigs.len() < 2 || contigs.len() > 16 || output.len() >= 16 {
        return;
    }
    let eligible = contigs
        .iter()
        .enumerate()
        .map(|(i, seq)| {
            i == primary || (seq.len() >= 500 && stats.coverage[i] * 5 >= (seq.len() - K + 1) * 4)
        })
        .collect::<Vec<_>>();
    if eligible.iter().filter(|&&yes| yes).count() < 2 {
        return;
    }
    let masks = evidence::masks(contigs, reads, &eligible);
    for index in choice::additional(&masks, &eligible, primary, 16 - output.len()) {
        let seq = &contigs[index];
        eprintln!(
            "IVANKA_INDEPENDENT_EXACT_PAIR component={index} len={}",
            seq.len()
        );
        output.push((
            format!(">ivanka_{} len={}", index + 1, seq.len()),
            seq.clone(),
        ));
    }
}

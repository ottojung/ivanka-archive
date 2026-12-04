use super::PairEvidence;
use super::{choice, supplement, Entry, Reads, Statistics};
pub(in super::super) fn choose(
    contigs: &[Vec<u8>],
    reads: &Reads,
    stats: &Statistics,
    eligible: &[bool],
    primary: usize,
    sequence: &[u8],
    masks: &PairEvidence,
) -> Vec<usize> {
    let mut result = choice::additional(&masks.unique, &masks.compatible, eligible, primary, 15);
    if result.is_empty() {
        result.extend(supplement(
            contigs,
            reads,
            stats,
            eligible,
            primary,
            sequence,
            &masks.unique,
        ));
    }
    result
}

pub(in super::super) fn emit(output: &mut Vec<Entry>, contigs: &[Vec<u8>], additional: Vec<usize>) {
    for index in additional {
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

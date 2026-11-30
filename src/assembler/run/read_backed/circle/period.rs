//! Reference-blind presentation-only window emission. Every window is a
//! subsequence of an existing entry; no base is invented or re-scored.
use super::overlap::{detect, windows};
use super::Reads;
// One overlapping pair bounds downstream presentation work.
pub(crate) const MAX_WINDOWS: usize = 2;

pub(crate) fn emit(selected: &mut Vec<(String, Vec<u8>)>, reads: &Reads) {
    let mut total = 0;
    let snapshot = selected.clone();
    for (group, (_, seq)) in snapshot.iter().enumerate() {
        if total >= MAX_WINDOWS || selected.len() + 2 > 16 {
            break;
        }
        if let Some((period, support)) = detect(seq, reads) {
            for (index, (start, end)) in windows(seq.len(), period).into_iter().enumerate() {
                if total >= MAX_WINDOWS || start >= end || end > seq.len() {
                    break;
                }
                selected.push((
                    format!(">ivanka_period_{}_w{}", group + 1, index + 1),
                    seq[start..end].to_vec(),
                ));
                total += 1;
                eprintln!(
                    "IVANKA_PERIOD_WINDOW group {} window {} offset [{}] support [{}]",
                    group + 1,
                    index + 1,
                    period,
                    support
                );
            }
        }
    }
}

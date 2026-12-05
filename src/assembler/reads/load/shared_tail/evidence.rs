use super::{mate, Pair};
pub(super) fn major((counts, total): ([usize; 4], usize)) -> Option<usize> {
    let i = (0..4).max_by_key(|&i| counts[i])?;
    (total > 0 && counts[i] * 100 >= total * 95).then_some(i)
}

pub(super) fn diverse((counts, total): ([usize; 4], usize)) -> bool {
    total > 0
        && counts.iter().filter(|&&n| n * 10 >= total).count() >= 3
        && counts.iter().all(|&n| n * 5 <= total * 3)
}

pub(super) fn rare_internal(sample: &[Pair], side: usize, anchor: &[u8], carriers: usize) -> bool {
    let mut internal = 0;
    for pair in sample {
        let read = mate(pair, side);
        if read.len() > anchor.len()
            && read[..read.len() - 1]
                .windows(anchor.len())
                .any(|w| w == anchor)
        {
            internal += 1;
            if internal * 100 > carriers {
                return false;
            }
        }
    }
    true
}

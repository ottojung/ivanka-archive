use super::{choice, discordant};

pub(super) fn select(
    contigs: &[Vec<u8>],
    masks: &[u16],
    eligible: &[bool],
    primary: usize,
) -> usize {
    let best = choice::choose(masks, eligible, primary);
    if best != primary {
        return best;
    }
    let lengths: Vec<_> = contigs.iter().map(Vec::len).collect();
    let best = discordant::prefer(masks, eligible, &lengths, primary);
    if best != primary {
        eprintln!("IVANKA_PRIMARY_DISCORDANT_BREADTH previous={primary} selected={best}");
    }
    best
}

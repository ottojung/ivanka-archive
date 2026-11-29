//! Fair, reference-blind placement cap for repeated candidate 31-mers.
use super::Hits;

const MAX_PLACEMENTS: usize = 8;

/// Keep repeated anchors the global cap would discard for every candidate.
///
/// The default rule drops a key with more than eight placements across the
/// whole candidate set. A repeat spread over near-related candidates is then
/// lost to all of them although each candidate has few placements. This rule
/// drops a key only when one candidate alone exceeds the bound, and otherwise
/// takes at most eight loci, one per candidate before a second from any. Every
/// key the default rule keeps is kept here unchanged, so read support can only
/// be restored, never removed. Truth and references never enter this decision.
pub(super) fn cap(loci: &mut Hits) {
    for positions in loci.values_mut() {
        positions.sort_unstable();
        let mut groups: Vec<(usize, Vec<usize>)> = Vec::new();
        for &(candidate, position) in positions.iter() {
            match groups.last_mut() {
                Some((owner, sites)) if *owner == candidate => sites.push(position),
                _ => groups.push((candidate, vec![position])),
            }
        }
        if groups.iter().any(|(_, sites)| sites.len() > MAX_PLACEMENTS) {
            positions.clear();
            continue;
        }
        let mut fair = Vec::with_capacity(MAX_PLACEMENTS.min(positions.len()));
        for depth in 0..MAX_PLACEMENTS {
            for (candidate, sites) in &groups {
                if let Some(&position) = sites.get(depth) {
                    fair.push((*candidate, position));
                    if fair.len() == MAX_PLACEMENTS {
                        break;
                    }
                }
            }
            if fair.len() == MAX_PLACEMENTS {
                break;
            }
        }
        *positions = fair;
    }
}

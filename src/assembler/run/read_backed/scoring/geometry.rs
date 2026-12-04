use super::anchor::{Anchors, Placement};

/// Two nonoverlapping unique anchors per mate, strict offset agreement,
/// contained opposite strands, inward outer span in the fixed 100..800 band.
pub(super) fn coherent(anchors: &[Anchors; 2], lengths: [usize; 2], length: usize) -> bool {
    match (anchors[0].resolved(), anchors[1].resolved()) {
        (Some(a), Some(b)) => inward(a, b, lengths, length),
        _ => false,
    }
}

fn inward(a: Placement, b: Placement, lengths: [usize; 2], length: usize) -> bool {
    if a.forward == b.forward {
        return false;
    }
    let Ok(x) = usize::try_from(a.start) else {
        return false;
    };
    let Ok(y) = usize::try_from(b.start) else {
        return false;
    };
    let Some(xend) = x.checked_add(lengths[0]) else {
        return false;
    };
    let Some(yend) = y.checked_add(lengths[1]) else {
        return false;
    };
    if xend > length || yend > length {
        return false;
    }
    let (left, right) = if a.forward { (x, yend) } else { (y, xend) };
    // 5-prime ends must face inward, including overlapping mates.
    right
        .checked_sub(left)
        .is_some_and(|span| (100..=800).contains(&span))
}

#[cfg(test)]
#[path = "geometry_tests.rs"]
mod tests;

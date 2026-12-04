//! A conservative detection margin at the nominal 15% abundance boundary.
//! The score-test scale is heuristic: fragments need not be IID or equally mappable.
pub(super) fn near_boundary(support: usize, total: usize) -> bool {
    if total == 0 || support > total || support * 100 < total * 12 {
        return false;
    }
    let deficit = (15 * total as u64).saturating_sub(100 * support as u64);
    // Three null standard deviations, without floating-point roundoff.
    deficit * deficit <= 9 * total as u64 * 15 * 85
}

/// A deliberately high-margin fallback: both independently placed fractions
/// must exceed the nominal boundary by five percentage points, and agree.
pub(super) fn strong_agreement(pair: usize, placed: usize, mate: usize, assigned: usize) -> bool {
    if placed == 0
        || assigned == 0
        || pair > placed
        || mate > assigned
        || pair * 5 < placed
        || mate * 5 < assigned
    {
        return false;
    }
    let a = pair as u64 * assigned as u64;
    let b = mate as u64 * placed as u64;
    a.abs_diff(b) * 20 <= placed as u64 * assigned as u64
}

#[cfg(test)]
mod tests {
    use super::{near_boundary, strong_agreement};

    #[test]
    fn high_margin_independent_agreement() {
        assert!(strong_agreement(30, 100, 300, 1000));
        assert!(strong_agreement(20, 100, 250, 1000));
        assert!(!strong_agreement(19, 100, 250, 1000));
        assert!(!strong_agreement(30, 100, 360, 1000));
        assert!(!strong_agreement(0, 0, 0, 0));
    }

    #[test]
    fn boundary_uncertainty_decreases_with_sample_size() {
        assert!(near_boundary(1500, 10000));
        assert!(near_boundary(1423, 10000));
        assert!(!near_boundary(1380, 10000));
        assert!(!near_boundary(14230, 100000));
    }

    #[test]
    fn never_accept_low_support_or_invalid_counts() {
        assert!(!near_boundary(5, 100));
        assert!(!near_boundary(11, 100));
        assert!(!near_boundary(0, 0));
        assert!(!near_boundary(101, 100));
    }
}

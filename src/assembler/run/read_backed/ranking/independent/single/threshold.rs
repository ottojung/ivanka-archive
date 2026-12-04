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

#[cfg(test)]
mod tests {
    use super::near_boundary;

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

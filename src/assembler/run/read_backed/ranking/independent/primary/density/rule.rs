pub(super) fn better(
    candidate: usize,
    baseline: usize,
    counts: &[usize],
    lengths: &[usize],
    repeats: &[usize],
    total: usize,
) -> bool {
    let (n, m) = (lengths[candidate] as u128, lengths[baseline] as u128);
    let (x, y) = (counts[candidate] as u128, counts[baseline] as u128);
    // A shorter path must preserve nearly all placed fragments and have a
    // lower repeated-window fraction; no preference for small local pieces.
    n > 0
        && n * 20 <= m * 19
        && n * 20 >= m * 17
        && x * 20 >= y * 19
        && x * 100 >= total as u128 * 15
        && x * m * 100 >= y * n * 105
        && repeats[candidate] as u128 * m < repeats[baseline] as u128 * n
}

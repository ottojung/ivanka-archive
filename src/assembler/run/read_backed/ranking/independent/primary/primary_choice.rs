pub(super) fn choose(masks: &[u16], eligible: &[bool], primary: usize) -> usize {
    let support = |i: usize| masks.iter().filter(|&&m| m & (1 << i) != 0).count();
    let baseline = support(primary);
    (0..eligible.len())
        .filter(|&i| eligible[i] && i != primary)
        .map(|i| (support(i), std::cmp::Reverse(i)))
        .filter(|&(n, _)| n * 4 >= baseline * 5 && n > baseline && n * 100 >= masks.len() * 15)
        .max()
        .map_or(primary, |(_, std::cmp::Reverse(i))| i)
}

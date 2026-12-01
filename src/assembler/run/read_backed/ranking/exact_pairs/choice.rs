// Compare the actual set of distinct observed pairs, not just its size.
// A replacement must lose no witnessed pair and both paths must explain
// at least 15% of all observed pairs exclusively relative to each other.
pub(super) fn best(masks: &[u16], eligible: &[bool], old: [usize; 2]) -> Option<[usize; 2]> {
    let old_mask = (1 << old[0]) | (1 << old[1]);
    let n = masks.len();
    if n == 0 {
        return None;
    }
    let mut best = None;
    let mut best_gain = 0;
    for i in 0..eligible.len() {
        if !eligible[i] {
            continue;
        }
        for (j, &ok) in eligible.iter().enumerate().skip(i + 1) {
            if !ok {
                continue;
            }
            let (a, b) = (1u16 << i, 1u16 << j);
            let mut exclusive = [0usize; 2];
            let mut gain = 0;
            let mut loss = false;
            for &mask in masks {
                let covered = mask & (a | b);
                loss |= covered == 0 && mask & old_mask != 0;
                exclusive[0] += usize::from(covered == a);
                exclusive[1] += usize::from(covered == b);
                gain += usize::from(covered != 0 && mask & old_mask == 0);
            }
            if !loss
                && exclusive.iter().all(|&x| x * 100 >= n * 15)
                && gain * 10 >= n
                && gain > best_gain
            {
                best = Some([i, j]);
                best_gain = gain;
            }
        }
    }
    best
}

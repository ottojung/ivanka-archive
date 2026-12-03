use super::K;
/// Streams orientation-independent 31-mer identities without storing windows.
/// An ambiguous base resets both strands, so no emitted k-mer spans it.
pub(crate) fn rolling_canonical_kmers(seq: &[u8]) -> impl Iterator<Item = u64> + '_ {
    rolling_canonical_positions(seq).map(|(_, key)| key)
}

/// Preserve the original window offset even after an ambiguous base reset.
pub(crate) fn rolling_canonical_positions(seq: &[u8]) -> impl Iterator<Item = (usize, u64)> + '_ {
    let (mut forward, mut reverse, mut valid) = (0u64, 0u64, 0usize);
    seq.iter().enumerate().filter_map(move |(pos, &b)| {
        let d = match b {
            b'A' => 0u64,
            b'C' => 1,
            b'G' => 2,
            b'T' => 3,
            _ => {
                forward = 0;
                reverse = 0;
                valid = 0;
                return None;
            }
        };
        forward = ((forward << 2) & ((1u64 << (2 * K)) - 1)) | d;
        reverse = (reverse >> 2) | ((3 - d) << (2 * (K - 1)));
        valid += 1;
        (valid >= K).then(|| (pos + 1 - K, forward.min(reverse)))
    })
}

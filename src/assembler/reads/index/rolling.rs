use super::{encode, INDEX_STEP, K};

// Move an indexed 31-mer forward by one 12-base sampling step.
pub(super) fn rolling_index(seq: &[u8], pos: usize, prior: Option<u64>) -> Option<u64> {
    let Some(mut code) = prior else {
        return encode(&seq[pos..pos + K]);
    };
    for &base in &seq[pos + K - INDEX_STEP..pos + K] {
        let digit = match base {
            b'A' => 0,
            b'C' => 1,
            b'G' => 2,
            b'T' => 3,
            _ => return None,
        };
        code = ((code << 2) & ((1u64 << (2 * K)) - 1)) | digit;
    }
    Some(code)
}

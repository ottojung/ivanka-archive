// Canonical identity is independent of the read strand.
pub(crate) fn identity<'a>(forward: &'a [u8], reverse: &'a [u8]) -> &'a [u8] {
    if forward <= reverse {
        forward
    } else {
        reverse
    }
}

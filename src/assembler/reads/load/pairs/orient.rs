use super::rc;

// Keep the original pair order and reverse quality characters with the bases.
pub(super) fn append(
    read: Vec<u8>,
    qual: Vec<u8>,
    seqs: &mut Vec<Vec<u8>>,
    quals: &mut Vec<Vec<u8>>,
) {
    let mut rqual = qual.clone();
    rqual.reverse();
    let reverse = rc(&read);
    seqs.push(read);
    quals.push(qual);
    seqs.push(reverse);
    quals.push(rqual);
}

use super::{io, mate_headers, shared_tail, validate, FastqSeqReader};
use std::io::BufRead;
pub(super) fn next_pair<A: BufRead, B: BufRead>(
    r1: &mut FastqSeqReader<A>,
    r2: &mut FastqSeqReader<B>,
) -> io::Result<Option<shared_tail::Pair>> {
    let (a, b) = (r1.read_seq()?, r2.read_seq()?);
    match (a, b) {
        (None, None) => Ok(None),
        (Some(a), Some(b)) => {
            if !mate_headers(&r1.header, &r2.header) {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "FASTQ read-pair IDs or mate designators disagree",
                ));
            }
            validate::indexed_length(&a)?;
            validate::indexed_length(&b)?;
            Ok(Some((a, b)))
        }
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "unequal mate counts",
        )),
    }
}

pub(super) fn prefix<A: BufRead, B: BufRead>(
    r1: &mut FastqSeqReader<A>,
    r2: &mut FastqSeqReader<B>,
    limit: usize,
) -> io::Result<(Vec<shared_tail::Pair>, bool)> {
    let mut pairs = Vec::new();
    while pairs.len() < limit {
        let Some(pair) = next_pair(r1, r2)? else {
            return Ok((pairs, true));
        };
        pairs.push(pair);
    }
    Ok((pairs, false))
}

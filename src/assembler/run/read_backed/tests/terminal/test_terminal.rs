use super::{circle, from_sequences};

fn bases(len: usize, seed: u64) -> Vec<u8> {
    let mut state = seed | 1;
    (0..len)
        .map(|_| {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            b"ACGT"[((state >> 33) & 3) as usize]
        })
        .collect()
}

fn fixture() -> (Vec<u8>, usize, usize) {
    let prefix = bases(350, 11);
    let middle = bases(1800, 23);
    let tail = bases(350, 37);
    let contig = [
        prefix.as_slice(),
        middle.as_slice(),
        prefix.as_slice(),
        tail.as_slice(),
    ]
    .concat();
    (contig, prefix.len(), prefix.len() + middle.len())
}

#[test]
fn unsupported_terminal_copy_is_trimmed() {
    let (contig, length, offset) = fixture();
    let reads = from_sequences(vec![
        contig[offset - 60..offset + 60].to_vec(),
        contig[offset + length - 60..offset + length + 60].to_vec(),
    ]);
    assert_eq!(circle::terminal_prefix_trim(&contig, &reads), length);
}

#[test]
fn supported_terminal_junction_is_preserved() {
    let (contig, length, offset) = fixture();
    let reads = from_sequences(vec![
        contig[length - 60..length + 60].to_vec(),
        contig[offset - 60..offset + 60].to_vec(),
        contig[offset + length - 60..offset + length + 60].to_vec(),
    ]);
    assert_eq!(circle::terminal_prefix_trim(&contig, &reads), 0);
}

#[test]
fn no_internal_copy_is_preserved() {
    let contig = bases(3000, 53);
    let reads = from_sequences(vec![contig[100..220].to_vec()]);
    assert_eq!(circle::terminal_prefix_trim(&contig, &reads), 0);
}

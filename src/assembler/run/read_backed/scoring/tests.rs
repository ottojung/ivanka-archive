#![cfg(test)]
mod cap_cases;
mod parity_cases;

fn contig() -> Vec<u8> {
    let mut state = 1u64;
    (0..180)
        .map(|_| {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            b"ACGT"[((state >> 33) & 3) as usize]
        })
        .collect()
}

fn reads(groups: Vec<Vec<u8>>, max_read_len: usize) -> super::super::Reads {
    super::super::Reads {
        seqs: groups,
        index: Default::default(),
        seed_counts: Default::default(),
        max_read_len,
        overlength_rejections: Default::default(),
        overhang_cache: Default::default(),
    }
}

fn pair(read: &[u8], mate: &[u8]) -> Vec<Vec<u8>> {
    vec![read.to_vec(), vec![], mate.to_vec(), vec![]]
}

use super::Reads;
use std::fs;

pub(in super::super) fn path(seed: u64, len: usize) -> Vec<u8> {
    let mut n = seed;
    (0..len)
        .map(|_| {
            n ^= n << 13;
            n ^= n >> 7;
            n ^= n << 17;
            b"ACGT"[(n & 3) as usize]
        })
        .collect()
}

pub(super) fn library(seq: &[u8], extension: &[u8], mode: usize) -> Reads {
    library_count(seq, extension, mode, 3)
}

pub(super) fn library_count(seq: &[u8], extension: &[u8], mode: usize, count: usize) -> Reads {
    let prefix = std::env::temp_dir().join(format!(
        "ivanka-terminal-{}-{mode}-{count}",
        std::process::id()
    ));
    let a = prefix.with_extension("r1.fq");
    let b = prefix.with_extension("r2.fq");
    let (mut first, mut second) = (String::new(), String::new());
    for i in 0..count {
        let mut read = [seq[seq.len() - 80..].to_vec(), extension.to_vec()].concat();
        if mode == 2 && i == 2 {
            read[80] = if read[80] == b'A' { b'C' } else { b'A' };
        }
        let mate = path(if mode == 1 { 99 } else { 99 + i as u64 }, 96);
        for (text, s) in [(&mut first, read), (&mut second, mate)] {
            text.push_str(&format!(
                "@p{i}\n{}\n+\n{}\n",
                String::from_utf8(s.clone()).unwrap(),
                "I".repeat(s.len())
            ));
        }
    }
    fs::write(&a, first).unwrap();
    fs::write(&b, second).unwrap();
    let reads = Reads::load(a.to_str().unwrap(), b.to_str().unwrap(), None).unwrap();
    fs::remove_file(a).unwrap();
    fs::remove_file(b).unwrap();
    reads
}

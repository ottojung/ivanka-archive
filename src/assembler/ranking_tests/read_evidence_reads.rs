use std::path::{Path, PathBuf};

pub(super) fn write_pairs(dir: &Path, minor: &[u8], sites: &[usize]) -> (PathBuf, PathBuf) {
    let tag = std::process::id();
    let a = dir.join(format!("ivanka-re-r1-{tag}.fastq"));
    let b = dir.join(format!("ivanka-re-r2-{tag}.fastq"));
    let (mut r1, mut r2) = (String::new(), String::new());
    for &at in sites {
        let qual = "I".repeat(160);
        for copy in 0..7 {
            let start = at - 80 + copy;
            let seq = String::from_utf8(minor[start..start + 160].to_vec()).unwrap();
            r1.push_str(&format!("@m{at}_{copy}/1\n{seq}\n+\n{qual}\n"));
            r2.push_str(&format!("@m{at}_{copy}/2\n{seq}\n+\n{qual}\n"));
        }
    }
    std::fs::write(&a, r1).unwrap();
    std::fs::write(&b, r2).unwrap();
    (a, b)
}

pub(super) fn cleanup(a: &Path, b: &Path) {
    std::fs::remove_file(a).unwrap();
    std::fs::remove_file(b).unwrap();
}

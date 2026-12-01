use super::verified;
use super::{rc, reads, sequence};

#[test]
fn exact_omission_budget_adds_only_supported_new_output() {
    let seed = sequence(90, 31);
    let old = sequence(90, 32);
    let novel = sequence(90, 33);
    let mut data = reads();
    for i in 0..20 {
        let mate = sequence(60, 90 + i);
        data.seqs
            .extend([novel.clone(), rc(&novel), mate.clone(), rc(&mate)]);
    }
    let path = std::env::temp_dir().join(format!("ivanka-refill-{}.fa", std::process::id()));
    std::fs::write(&path, [b">seed\n".as_slice(), &seed, b"\n"].concat()).unwrap();
    let original = vec![seed.clone(), old.clone()];
    let mut contigs = original.clone();
    verified(&mut contigs, &data, path.to_str().unwrap(), 0).unwrap();
    assert_eq!(contigs, original);
    verified(&mut contigs, &data, path.to_str().unwrap(), 1).unwrap();
    std::fs::remove_file(path).unwrap();
    assert_eq!(contigs, vec![seed, old, novel]);
}

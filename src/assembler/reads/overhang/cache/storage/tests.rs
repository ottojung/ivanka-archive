use super::*;

#[test]
fn large_entries_are_returned_without_retention_or_mutating_evidence() {
    let mut storage = CacheStorage::default();
    let large = Rc::new((vec![Vec::with_capacity(BUDGET)], Vec::new()));
    storage.remember(b"large", &large);
    assert_eq!(storage.len(), 0);
    let value = Rc::new((vec![Vec::with_capacity(BUDGET / 2)], vec![1]));
    storage.remember(b"first", &value);
    storage.remember(b"second", &value);
    assert!(storage.get(b"first").is_none());
    assert!(Rc::ptr_eq(storage.get(b"second").unwrap(), &value));
    assert!(storage.bytes <= BUDGET);
    assert_eq!(value.1, [1]);
}

use super::{highq, syn};

#[test]
fn streamed_pair_calls_match_eager_in_original_order() {
    for linked in [false, true] {
        let (chim, truth, reads) = syn(linked);
        let mut quals = highq(&reads);
        for (i, q) in quals.iter_mut().enumerate() {
            if i % 3 == 0 {
                q[50] = b'!';
            }
        }
        for seq in [chim, truth] {
            let eager = super::super::scan::eager_observations(&seq, &reads, &quals);
            let streamed: Vec<_> = super::super::scan::observations(&seq, &reads, &quals).collect();
            assert_eq!(streamed, eager);
        }
    }
}

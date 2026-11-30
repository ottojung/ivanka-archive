//! Optional MiCall adapter contract: already-emitted G2P seeds are not
//! emitted again by the assembler. No external references are consulted.
use super::{canonical_kmer, fasta_seeds, rc};
use std::collections::{HashMap, HashSet};
mod native_shadow;
mod shadow;
mod shadow_counts;
#[cfg(test)]
mod shadow_test;
use std::io;

fn canonical(seq: &[u8]) -> Vec<u8> {
    let reverse = rc(seq);
    if seq < reverse.as_slice() {
        seq.to_vec()
    } else {
        reverse
    }
}

/// Retain only native paths not already carried by caller-supplied seeds.
pub(super) fn keep_indices(
    contigs: &[Vec<u8>],
    path: &str,
    counts: &HashMap<u64, u32>,
) -> io::Result<Vec<usize>> {
    let seeds = fasta_seeds(path)?;
    let supplied = seeds
        .iter()
        .map(|seq| canonical(seq))
        .collect::<HashSet<_>>();
    let mut kept = contigs
        .iter()
        .enumerate()
        .filter_map(|(index, seq)| {
            (!supplied.contains(&canonical(seq)) && !shadow::low_abundance(seq, &seeds, counts))
                .then_some(index)
        })
        .collect::<Vec<_>>();
    native_shadow::retain(contigs, &mut kept, counts);
    eprintln!(
        "IVANKA_NATIVE_SUPPLIED_SEED_DUPLICATES removed={} remaining={}",
        contigs.len() - kept.len(),
        kept.len()
    );
    Ok(kept)
}

#[cfg(test)]
mod tests;

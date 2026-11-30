use super::phase_veto;
use super::Prepared;

// Veto inferred candidates and rescue independently, preserving seed prefix.
pub(super) fn vet(mut prepared: Prepared) -> Prepared {
    let reads = &prepared.reads;
    let evidence = phase_veto::prepare(&reads.seqs, &reads.quals);
    (prepared.contigs, prepared.support) = phase_veto::reject_with(
        &evidence,
        prepared.contigs,
        prepared.support,
        &reads.seqs,
        prepared.protected,
    );
    prepared.rescue = prepared
        .rescue
        .and_then(|seq| phase_veto::vet_rescue_with(&evidence, seq, &reads.seqs));
    prepared
}

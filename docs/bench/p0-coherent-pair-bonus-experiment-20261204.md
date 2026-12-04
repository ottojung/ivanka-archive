# Experimental paired geometry bonus

This is a reference-blind native ranking experiment on the per-path
repeat-cap candidate (35a59e3d). It preserves the existing original-pair
count and 31-mer depth exactly. The index already groups exact hit loci
by candidate; a key is used for placement only when it occurs at one
locus in that candidate. Other candidate paths do not affect uniqueness.

For each original mate, all such sampled 31-mer anchors must agree on
the projected start and orientation, with at least two nonoverlapping
anchors. Both placements must be fully contained in the candidate, in
opposite inward orientations with projected outer span 100--800 nt.
Count a coherent original pair at most once per candidate. The span
band is an experimental fixed policy, not a learned insert distribution.
No claim of independent molecules, long-range phase, or exact whole-read
alignment follows from anchor agreement. Repeated anchors are ignored
for placement but retain their previous local depth contribution.

Replace the original breadth score C^2 P / L with C^2 (P+G) / L,
where G is the number of coherent pairs and 0 <= G <= P. Use the
original score and tie-breaks after equality. This is a bounded reward,
not rejection of unresolved, short or overhanging mates. It may still
favor a shorter path with well-observed fragments over a longer sparse
one. The geometry work also adds some temporary per-pair memory.

The exact 198-case native screen uses the original read hashes, empty
environment, and previous per-path outputs. Raw-read support comparisons
are diagnostic, not integrated alignment evidence. Do not promote based
on this experiment alone; no changes to MiCall, P0/P1 qualification,
or the current main assembler.

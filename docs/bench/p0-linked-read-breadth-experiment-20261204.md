# Experimental locally linked read breadth

This is a reference-blind native candidate ranking experiment based on
the per-path repeat-cap candidate (35a59e3d). No MiCall change or
qualification change is implied.

The existing per-path score is C^2 P / L, where C counts 31-mer loci
supported by at least three original pairs, P counts supporting pairs,
and L is the candidate's number of 31-mer positions (at least one).
The existing score treats disconnected supported islands as one
component.

The experimental scorer retains exactly the existing depth and pair
counting. For each exact 31-mer hit in the original mate, it checks the
next two called bases in the same strand and contig position. A link
is counted at most once per original pair, and at least three distinct
pairs must support the link. The resulting 33-mer connects three
consecutive 31-mer start positions. Adjacent links induce components;
unsupported/unlinked positions cannot create connectivity by themselves.
Let C_i count the covered 31-mer loci in each linked component. Replace
C^2 by sum_i C_i^2, using the same P and L and the previous ranking as
the tie-break. If all supported positions are connected, this is
identical to the old breadth term.

This is a local continuity proxy, not a haplotype phasing proof. A true
path with sparse coverage or a repeat may be penalized. The added link
counts also consume RAM, so native improvements alone are not grounds
for promotion. Retain the currently demonstrated main assembler. Screen
all 198 physical inputs with authenticated original pairs, empty
environment, exact previous binary/output and current binary pins.
Changed native outputs can be compared by independent raw-read support;
only guarded frozen-MiCall integrated evidence may support promotion.

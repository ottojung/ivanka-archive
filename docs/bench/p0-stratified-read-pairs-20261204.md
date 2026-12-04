# Experimental systematic sampling for read-backed ranking

The original per-path selector scans at most the first 80,000 original read
pairs in file order. If input reads have spatial, sequencing-order or
sample-processing structure, this prefix can underrepresent evidence that
appears later in the file.

For the same limit, divide the entire ordered stream into equally sized
strata and take the pair at each midpoint. Keep each four-orientation
original-pair group together. Use every pair in original order when the
total does not exceed the limit. This changes only the bounded selection
scan; the initial seed count and indexed read corpus remain unchanged.

This is not an order-invariant or randomized sample, and systematic
sampling can itself be biased by periodic input order. It makes no claim
about independent molecules, insert length, viral abundance, or global
haplotype phase. It does not increase the existing pair budget.

The native comparison is predeclared for all 198 physical cases, with
original input digests, exact previous per-path binary and output digests,
and empty environment. Raw read evidence is a diagnostic, not a
qualification gate. Do not promote this experiment without independently
verified frozen-MiCall integrated evidence.

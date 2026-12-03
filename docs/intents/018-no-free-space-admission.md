# Intent 018: Benchmark execution is independent of available disk space

**Binding founder decision, November 29, 2026.**

No benchmark may check the available filesystem space to decide whether to
start, continue, retry, or stop a case, a cohort, a required image build, or
a benchmark-related preparation step. There is no minimum free-space floor,
reservation, or projected-free-space admission threshold, including zero.
Do not merely change a threshold to a smaller number.

Remove free-space checks from P0, P1 and PX, including remap, the dispatcher,
service wrappers, image builders, readiness checks, retry authorization,
and independent runtime watchdogs. A filesystem-capacity query must not be
part of a benchmark execution or admission path. Disk-use maintenance and
monitoring may be performed independently, never as a condition of benchmark
progress.

Keep source and image identity checks, exclusive worker ownership, existing
CPU, RAM and wall-time rules, scientific criteria and immutable evidence.
Clean disposable scratch promptly after each proven-dead terminal run,
including failed and retryable attempts. Extract diagnostics and retain
final scientific/native outputs, inputs, logs and receipts; delete regenerable
intermediates instead of archiving them. Unproven ownership remains fail-closed.
Handle actual I/O errors
(including ENOSPC) explicitly; never fabricate a result or overwrite an
earlier receipt. Actual I/O failure is not evidence of an assembler's
scientific inferiority. Retrying after remediation must preserve provenance.

This intent expressly supersedes every earlier free-space reserve or disk
reservation requirement in other intents, work plans, operational notes,
service definitions and guard policies. Historical measurements are not
rewritten. No free-space threshold may be reinstated as a deployment gate.

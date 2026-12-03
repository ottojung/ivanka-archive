# Assembler Bench data branch

The source branch and GitHub Pages contain only frontend and benchmark
software. The current public data lives in the same repository's
`benchmark-data` branch, in a single `snapshot.gz` file. No Skrynia
credential or endpoint is involved.

## Publication contract

The data branch is a rolling, signed, parentless snapshot. It is not a
development branch and must never be merged into main. The publisher
updates only this dedicated ref, using an exact expected-tip force-with-lease.
An unchanged logical snapshot produces no commit. This avoids recreating a
large data-only ancestry on the new branch; old GitHub objects may still
be retained by GitHub or other refs. Current and historical benchmark
results remain in the seven assets inside the snapshot.

The gzip frame contains a one-line JSON schema/length/digest header followed
by the exact UTF-8 bytes of all seven assets in fixed order. One public,
credential-free GET from raw.githubusercontent.com supplies a consistent
generation to the browser. SHA-256 checks detect corrupt assets. The browser
never receives Git credentials, and Pages does not include result data.
GitHub raw caching can delay visibility by approximately five minutes.
The 90 MiB compressed-file limit fails closed before GitHub's file limit.

## Publisher operation (marceline-dev)

The existing publisher lock and source/receipt validation remain in use.
The branch service creates a fresh private staging directory for each cycle,
restores the last signed branch snapshot, and runs the existing measurement
generators there. It validates the complete public data and vocabulary before
committing and verifies Git readback before advancing any registry pointer.
Failed cycles leave the prior published snapshot in place.

The stable service entrypoint runs
`neutral_bench_publish_branch_service.py --script <stable-shell-script> --stage-parent <existing-directory>`.
The shell script is source-controlled, but deployed outside its resettable
checkout. The existing Git identity and authorized signing key are used.
Bootstrap is an explicit validated publish with a prior file containing
`absent`; the ongoing publisher refuses to bootstrap from an absent data ref.

## History rewrite

`scripts/rewrite_benchmark_history.py` removes only historical
`site/bench/data` trees and prunes data-only non-merge commits. It preserves
original authors, committers, timestamps (including offsets), messages, and
remaining topology. Re-signatures use the original OpenPGP signature packet
creation timestamp, or the original committer timestamp when the original
commit was unsigned; the mapping records which rule was used. These are new
signatures carrying historical metadata, not original signatures.

The script performs an isolated rewrite and never pushes. Retain a verified
original-history backup and the old/new mapping. Validate a standalone
filtered repository before publishing it as `main-new` only. The founder
owns the final cutover. Do not rewrite other existing branches or tags.

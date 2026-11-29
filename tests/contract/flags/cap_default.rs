use super::{command, fixture, Fixture};
use std::process::Command;

#[test]
fn help_publishes_the_cap24_default_and_unchanged_safety_maximum() {
    let output = command().arg("--help").output().unwrap();
    assert!(output.status.success());
    let text = String::from_utf8(output.stdout).unwrap();
    assert!(
        text.contains("--max-contigs N (default 24, maximum 1000)"),
        "{text}"
    );
}

#[test]
fn explicit_cap16_override_still_runs_with_the_frozen_default_contract() {
    let case = Fixture::new();
    let output = Command::new(env!("CARGO_BIN_EXE_ivanka"))
        .env_clear()
        .arg("--reads1")
        .arg(fixture("a_R1.fastq"))
        .arg("--reads2")
        .arg(fixture("a_R2.fastq"))
        .args(["--max-contigs", "16"])
        .arg("--output")
        .arg(case.path("cap16.fa"))
        .output()
        .unwrap();
    assert!(output.status.success());
    assert!(case.path("cap16.fa").is_file());
}

"""Fail-closed, privacy-checked, static GitHub Pages publisher for /bench/."""
import argparse
import json
import re
import shutil
from pathlib import Path

from . import run_storage
from .container_image_identity import validate as check_container_image_ids
from .public_fork_provenance import check as check_fork_provenance
from .public_validation import check_public_site
from .publication import SCHEMA
from .site_validation import check_mapping_snapshot

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site/bench"
ALIAS = re.compile(r"^R[0-9]{3}$")
HXB2_ALIAS = re.compile(r"^H[0-9]{3}$")
HXB2_COHORT_SHA = "964fff8226beef4787226a5542dc2667fff0102bea0b4f4694686b11af1f7f5a"
RUN = re.compile(r"^[a-zA-Z0-9_-]+$")
SECRET = re.compile(r"/workspace/|/home/|_R[12]_[0-9]{3}|"
                    r"\.fastq(?:\.gz)?|private[-_]sample|patient[-_](?:id|name)",
                    re.IGNORECASE)


def validate_frontend(site=SITE):
    source = Path(site)
    required = ("index.html", "style.css", "subjects.js",
                "metric_descriptions.js", "rankings.js", "distribution.js", "compare_views.js",
                "overview.js", "app.js", "version_history.js", "branch_data.js")
    if any(not (source / name).is_file() for name in required):
        raise ValueError("incomplete /bench site assets")
    html = (source / "index.html").read_text()
    js = (source / "app.js").read_text()
    for link in ('href="./style.css"', 'src="./subjects.js"',
                 'src="./app.js"', 'src="./compare_views.js"', 'src="./branch_data.js"',
                 'src="./metric_descriptions.js"',
                 'src="./version_history.js"',
                 'id="runSelect"', 'id="resultRows"',
                 'id="comparisonChart"', 'id="distributionPanel"',
                 'id="distributionChart"', 'id="distributionClose"',
                 'id="sampleDialog"', 'id="sampleDialogMetrics"',
                 'id="sampleDialogClose"', 'id="dominanceMatrix"',
                 'id="dominanceSubjects"', 'id="subjectSearch"',
                 'id="subjectsCount"', 'id="metricControls"',
                 'id="diagnosticMetric"',
                 'id="diagnosticExplanation"',
                 'id="singleDirection"', 'id="psiExponent"',
                 'id="exponentControls"', 'id="momentLegend"',
                 'id="totalMode"', 'id="pairwiseMode"',
                 'id="totalPanel"', 'id="pairwisePanel"',
                 'id="additionalRequirements"', 'id="measurementFilter"',
                 ):
        if link not in html:
            raise ValueError(f"missing standalone Pages asset/control: {link}")
    if ("BenchDistribution.model(values)" not in js
            or 'button[data-tool]' not in js
            or "function drawDistribution()" not in js):
        raise ValueError("ranking bars must reveal metric distributions")
    views = (source / "compare_views.js").read_text()
    if ("BenchViews.sampleTable(" not in js
            or "BenchViews.matrixPlots(" not in js
            or "function matrixPlots(" not in views
            or "function sampleTable(" not in views):
        raise ValueError("missing all-metric sample dialog or paired density charts")
    if 'id="realProgress"' in html:
        raise ValueError("obsolete physical-progress banner reintroduced")
    if ('id="toolProgress"' in html or "Completed MiCall arms" in js
            or "Cases with results" in js or "run.status_reason" in js):
        raise ValueError("benchmark overview cannot be an execution dashboard")
    if ('src="./overview.js"' not in html
            or not (source / "overview.js").is_file()
            or "BenchOverview.summary(" not in js
            or "BenchOverview.notice(" not in js
            or "BenchOverview.coverage(" not in js):
        raise ValueError("missing results-based overview or minimal top notice")
    if ('id="comparatorProgress"' in html
            or (source / "comparator-progress.js").exists()
            or (source / "data/comparator-progress.json").exists()):
        raise ValueError("rerun-specific dashboard must not diverge from runs.json")
    if 'snapshot.get("mapping-diagnostics.json")' not in js:
        raise ValueError("mapping report must use the branch snapshot")
    if (any(name not in js for name in
            ("function drawDominance()", "function drawDiagnostics()",
             "function drawSubjectControls()", "function selectedSubjects()",
             "BenchRanks.summary(", "BenchRanks.pairs(",
             "info.description", "info.denominator",
             "state.diagnostics?.metric_catalog"))):
        raise ValueError("public site lacks checkbox subjects or metric explanations")
    ranks = (source / "rankings.js").read_text()
    if (any(name not in ranks for name in
            ("function summary(", "function measurements(", "function pairs(",
             "expected_sample_count", "snapshot.tools?.[tool]?.values?.[key]"))):
        # The selector must rank any real metric using only measured cases.
        raise ValueError("public site lacks comparable numeric metric ranking")
    if (not (html.index('class="compare"') < html.index('class="dominance"')
             < html.index('class="samples"'))):
        raise ValueError("single-metric, Ψ matrix, and case table out of order")
    if ('<details class="subject-panel" id="additionalRequirements">' not in html
            or 'function drawMode()' not in js
            or 'BenchRanks.cases(' not in js
            or 'params.set("mode",state.mode)' not in js):
        raise ValueError("exclusive comparison modes or folded requirements missing")
    if any(f'id="{name}"' in html for name in ("psiMetric", "firstTool", "comparisonTool")):
        raise ValueError("duplicate metric or assembler selectors are forbidden")
    if "id=\"scoreView\"" in html or "id=\"timeView\"" in html:
        raise ValueError("alignment/runtime-only comparison controls forbidden")
    subjects = (source / "subjects.js").read_text()
    if (any(name not in subjects for name in
            ("function conjunction(", "function criterion(", "does-not-dominate",
             "incomplete", "unresolved"))):
        raise ValueError("public matrix subject conjunction is not fail-closed")
    if "function cellText(" in js:
        raise ValueError("dominance cells must not replace proof with numeric scores")
    if (any(name not in js for name in
            ("BenchSubjects.observedVerdict(result)", "esc(verdict.label)",
             "BenchSubjects.verdict(result.status)",
             "BenchSubjects.evidence(result)", 'class="dom-verdict"',
             "evidence.description", 'esc(label)')) or
            any(name not in subjects for name in
                ("function observedVerdict(result)", "function verdict(status)",
                 "function evidence(result, limit=2)",
                 'item.paired+"/"+item.expected')) or
            'class="dominance-key"' not in html or
            any(marker in js[js.index("function drawDominance()"):
                              js.index("function render()")]
                for marker in ('class="dom-preview"', 'class="dom-preview-row"',
                               'class="dom-scope-label"'))):
        raise ValueError("matrix must show a compact verdict and preserve detailed evidence")
    if (any(option not in html for option in
            ('<option value="all">All</option>',
             '<option value="0">0</option>',
             '<option value="1" selected>1</option>',
             '<option value="2">2</option>',
             '<option value="Infinity">∞</option>')) or
            'function moment(entry, exponent, context)' not in subjects or
            'BenchSubjects.moment(' not in js or
            'params.set("psi_r",state.psiExponent)' not in js or
            'function primarySubject()' not in js):
        raise ValueError("matrix lacks shared-metric Ψ(0,1,2,∞) numeric views")
    if any(token not in js for token in ("function toolLabelHtml(",
                                          "function na(")):
        raise ValueError("ordinary tool label and N/A display contract missing")
    views_text = (source / "compare_views.js").read_text()
    if ("label(run," not in views_text
            or "N/A means unavailable" not in views_text):
        raise ValueError("case detail must show published labels and N/A")
    if ("BenchBranchData.load()" not in js or 'snapshot.get("runs.json")' not in js
            or 'fetch("./data/' in js):
        raise ValueError("client must use the dedicated data branch snapshot")
    if any(token in js for token in ("setInterval(", "setTimeout(",
                                      "EventSource(", "WebSocket(")):
        raise ValueError("static benchmark website must never poll or stream")

    if re.search(r"<script[^>]*src=[\"']https?://", html):
        raise ValueError("third-party script dependency forbidden")
    classification = re.compile(
        r'reference[- ]based|not de novo|--denovo|tool_modes|method-badge|'
        r'methodNotes|diagnostic_methods|"de_novo"|"denovo"|"method_kind"|'
        r'"reference_based"|"diagnostic_only"|"tool_notes"', re.IGNORECASE)
    for path in source.rglob("*"):
        if (path.is_file() and "data" not in path.relative_to(source).parts
                and path.suffix in {".js", ".css", ".html", ".json"}
                and classification.search(path.read_text())):
            raise ValueError(
                f"assembler method classification in public asset: {path.name}")
    return classification


def validate_public_site(site=SITE):
    from .branch_data import ASSETS
    source = Path(site)
    classification = validate_frontend(source)
    for name in ASSETS[1:]:
        path = source / "data" / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing or unsafe public asset: " + name)
        if classification.search(path.read_text()):
            raise ValueError("assembler method classification in public asset: " + name)
    logical_runs = run_storage.read_bytes(source).decode("utf-8")
    if classification.search(logical_runs):
        raise ValueError("assembler method classification in public run snapshot")
    report = json.loads(logical_runs)
    if report.get("schema") != SCHEMA or not isinstance(report.get("runs"), list):
        raise ValueError("unsupported public result schema")
    checked = check_public_site(source)
    check_container_image_ids(source)
    for run in report["runs"]:
        for sample in run.get("samples", []):
            for arm in sample.get("diagnostics", {}).values():
                if any(arm.get(key) is not None
                       for key in arm.get("unavailable_reasons", {})):
                    raise ValueError("unavailable metric carries a value")
    for run in report["runs"]:
        if not RUN.fullmatch(run["id"]):
            raise ValueError("invalid public run identifier")
        check_fork_provenance(source, run)
    check_mapping_snapshot(source, report)
    if SECRET.search(json.dumps(report)):
        raise ValueError("private sample path or identifier in public report")
    return checked


def build(output, site=SITE):
    validate_frontend(site)
    destination = Path(output)
    if destination.exists():
        raise FileExistsError("refusing to overwrite an existing Pages build")
    destination.mkdir(parents=True)
    shutil.copytree(site, destination / "bench", ignore=shutil.ignore_patterns("data"))
    (destination / ".nojekyll").write_text("")
    (destination / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Assembler Bench · MiCall comparisons</title>'
        '<meta http-equiv="refresh" content="0;url=./bench/">'
        '<a href="./bench/">Open the Assembler Bench</a></html>')
    print(f"PAGES_BUILD_VERIFIED source-only route=/bench/ path={destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--site", type=Path, default=SITE)
    args = parser.parse_args()
    build(args.output, args.site)


if __name__ == "__main__":
    main()

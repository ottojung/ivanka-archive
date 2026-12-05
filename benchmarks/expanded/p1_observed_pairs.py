"""Prioritize P1 engineering using paired observations only, not a gate.

The incomplete selected cohort can show the current paired sign/magnitude
patterns without implying full-cohort dominance. Preserve the P1 unweighted
covered alignment definition and complete-seven-row RAM rule exactly.
"""
from psi_acceptance import summarize
from benchmarks.weighted_alignment import covered_arm
from .gate_metrics import complete_ram, execution_successful, ram, successful
from .gate_ram_evidence import attach_resources


def describe(pairs, *, alignment):
    if not pairs:
        return {"pairs":0,"status":"no_comparable_pairs","psi":None,
                "largest_observed_losses":[],"largest_observed_gains":[]}
    values=[v for _,v in pairs]
    try:
        proof=summarize(values,search_roots=False,interval_certificate=alignment)
    except ValueError:
        proof=None
    status=("positive_on_observed_subset" if proof and proof["positive_all_nonnegative"]
            else "not_proven_positive_on_observed_subset")
    def items(rows):
        return [{"case":case,"difference":delta} for case,delta in rows[:5]]
    return {"pairs":len(pairs),"status":status,"psi":proof,
            "largest_observed_losses":items(sorted(((c,v) for c,v in pairs if v<0),
                                                   key=lambda x:(x[1],x[0]))),
            "largest_observed_gains":items(sorted(((c,v) for c,v in pairs if v>0),
                                                   key=lambda x:(-x[1],x[0])))}


def observed_pairs(rows, competitors, resources=None):
    deltas={t:{"covered":[],"ram":[]} for t in competitors}
    names=set()
    for row in attach_resources(rows,resources or {}):
        case=row["id"]
        if case in names:
            raise ValueError("duplicate observed case")
        names.add(case)
        arms={t:covered_arm(a,"synthetic") for t,a in row["results"].items()}
        candidate=arms.get("ivanka")
        if successful(candidate):
            for tool in competitors:
                rival=arms.get(tool)
                if successful(rival):
                    deltas[tool]["covered"].append((case,candidate["score"]-rival["score"]))
        if execution_successful(candidate):
            rivals={t:arms[t] for t in competitors if execution_successful(arms.get(t))}
            if complete_ram(candidate,rivals,competitors):
                for tool,rival in rivals.items():
                    deltas[tool]["ram"].append((case,ram(rival)-ram(candidate)))
    return {"schema":"ivanka.p1.observed-pairs.v1",
            "scope":"incomplete_selected_cohort_diagnostic_only",
            "qualification_claim":False,"root_search_complete":False,
            "alignment_difference":"candidate_covered_score_minus_rival_covered_score",
            "ram_difference":"rival_whole_container_sampled_rss_bytes_minus_candidate",
            "comparisons":{tool:{"covered":describe(axes["covered"],alignment=True),
                                 "ram":describe(axes["ram"],alignment=False)}
                           for tool,axes in deltas.items()}}

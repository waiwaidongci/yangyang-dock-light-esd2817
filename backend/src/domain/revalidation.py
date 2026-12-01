"""Blind-sample validation of a screening parameter change.

The same blind batch is screened once with the locked base parameters and once
with the proposed parameters. Independent retest verdicts (which lamps truly
need recalibration) then decide which screening missed fewer faults and whether
it raised more false alarms. Certification requires strictly fewer misses, no
increase in false alarms, and the proposed screening passing the original
release gate in `decision.RULE`.
"""
from src.domain import algorithm, decision


def screen(rows, parameters):
    """Run the original screening once and keep the validation evidence."""
    result = algorithm.evaluate(rows, parameters)
    return {
        "parameters": parameters.model_dump(),
        "metrics": result["metrics"],
        "handoff": decision.handoff(result),
        "flags": {record["id"]: record["review"] for record in result["records"]},
    }


def confusion(flags, faulty):
    """Missed faults and false alarms of one screening against retest verdicts."""
    missed = sum(1 for sample_id in faulty if not flags[sample_id])
    alarms = sum(1 for sample_id, flagged in flags.items() if flagged and sample_id not in faulty)
    return {"missed": missed, "false_alarms": alarms}


def evaluate_gate(baseline, proposed, faulty):
    """Compare both locked screenings against the independent retest verdicts."""
    old = confusion(baseline["flags"], faulty)
    new = confusion(proposed["flags"], faulty)
    checks = {
        "fewer_misses": new["missed"] < old["missed"],
        "false_alarms_not_increased": new["false_alarms"] <= old["false_alarms"],
        "release_gate_met": bool(proposed["handoff"]["eligible"]),
    }
    return {
        "baseline": old,
        "proposed": new,
        "faulty_count": len(faulty),
        "release_rule": dict(decision.RULE),
        "checks": checks,
        "passes": all(checks.values()),
    }

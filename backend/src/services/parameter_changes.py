from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import revalidation
from src.domain.contract import Parameters
from src.enums import ChangeState, RetestVerdict
from src.errors import Problem
from src.models import audit, datasets, parameter_changes

# Serializes blind-batch registration against unblinding, so a batch is either
# locked while its lamps are still blind or rejected because they no longer are.
BLIND_REGISTRY_LOCK = 71929


def _faulty_ids(verdicts):
    return {sample_id for sample_id, verdict in verdicts.items() if verdict == RetestVerdict.FAULTY}


def _public_screening(screening):
    return {"parameters": screening["parameters"], "metrics": screening["metrics"],
            "handoff": screening["handoff"]}


def _detail(conn, change):
    dataset = datasets.retrieve(conn, change["dataset_id"])
    certificate = parameter_changes.certificate_for(conn, change["id"])
    comparison = None
    if change["retest_verdicts"] is not None:
        comparison = revalidation.evaluate_gate(
            change["baseline_screening"], change["proposed_screening"],
            _faulty_ids(change["retest_verdicts"]),
        )
    return {
        "id": change["id"],
        "dataset_id": change["dataset_id"],
        "dataset_sha256": dataset["checksum"],
        "state": change["state"],
        "base_parameters": change["base_parameters"],
        "proposed_parameters": change["proposed_parameters"],
        "sample_count": dataset["row_count"],
        "created_by": change["creator"],
        "created_at": change["created_at"],
        "retest_recorded_at": change["retest_recorded_at"],
        "unblinded_at": change["unblinded_at"],
        "certified_at": change["certified_at"],
        "voided_at": change["voided_at"],
        "screening": {
            "baseline": _public_screening(change["baseline_screening"]),
            "proposed": _public_screening(change["proposed_screening"]),
        },
        "comparison": comparison,
        "certificate_id": certificate["id"] if certificate else None,
    }


def create(data, actor_id):
    with pool.connection() as conn:
        dataset = datasets.retrieve(conn, data.dataset_id)
        if dataset is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (BLIND_REGISTRY_LOCK,))
        if parameter_changes.pending(conn) is not None:
            raise Problem(409, "change_pending", "Another parameter change is still being validated.")
        base = parameter_changes.current_parameters(conn) or Parameters().model_dump()
        proposed = data.proposed_parameters.model_dump()
        if proposed == base:
            raise Problem(422, "parameters_unchanged", "Proposed parameters match the current screening parameters.")
        sample_ids = [row["id"] for row in dataset["rows"]]
        overlap = parameter_changes.unblinded_overlap(conn, sample_ids)
        if overlap:
            raise Problem(
                422, "lamps_already_unblinded",
                f"Batch contains lamps unblinded earlier (e.g. {', '.join(overlap)}); "
                "a lamp once unblinded no longer counts as a blind sample in any batch.",
            )
        try:
            baseline = revalidation.screen(dataset["rows"], Parameters.model_validate(base))
            proposed_screening = revalidation.screen(dataset["rows"], data.proposed_parameters)
        except ValueError as error:
            raise Problem(422, "screening_failed", str(error)) from None
        try:
            change = parameter_changes.create(
                conn, data.dataset_id, base, proposed, baseline, proposed_screening, actor_id,
            )
        except UniqueViolation:
            raise Problem(409, "change_pending", "Another parameter change is still being validated.") from None
        audit.record(conn, actor_id, "parameter_change.locked", change["id"], {
            "dataset_id": str(data.dataset_id), "base_parameters": base, "proposed_parameters": proposed,
        })
        return detail(conn, change["id"])


def list_changes(limit, offset):
    with pool.connection() as conn:
        return parameter_changes.latest(conn, limit, offset)


def detail(conn, change_id):
    change = parameter_changes.retrieve(conn, change_id)
    if change is None:
        raise Problem(404, "change_missing", "Parameter change was not found.")
    return _detail(conn, change)


def read(change_id):
    with pool.connection() as conn:
        return detail(conn, change_id)


def record_retest(change_id, data, actor_id):
    verdicts = {sample_id: verdict.value for sample_id, verdict in data.verdicts.items()}
    with pool.connection() as conn:
        change = parameter_changes.retrieve(conn, change_id, lock=True)
        if change is None:
            raise Problem(404, "change_missing", "Parameter change was not found.")
        if change["state"] != ChangeState.LOCKED:
            raise Problem(409, "change_not_locked", "Retest verdicts can only be recorded while the change is locked.")
        if change["retest_recorded_at"] is not None:
            raise Problem(409, "retest_finalized", "Independent retest verdicts are already final for this change.")
        dataset = datasets.retrieve(conn, change["dataset_id"])
        expected = {row["id"] for row in dataset["rows"]}
        if set(verdicts) != expected:
            missing = sorted(expected - set(verdicts))[:5]
            extra = sorted(set(verdicts) - expected)[:5]
            raise Problem(
                422, "retest_coverage",
                f"Verdicts must cover every blind sample exactly once. Missing: {missing or 'none'}; unknown: {extra or 'none'}.",
            )
        parameter_changes.record_retest(conn, change_id, verdicts, actor_id)
        audit.record(conn, actor_id, "parameter_change.retest_recorded", change_id,
                     {"samples": len(verdicts), "faulty": len(_faulty_ids(verdicts))})
        return detail(conn, change_id)


def unblind(change_id, actor_id):
    with pool.connection() as conn:
        change = parameter_changes.retrieve(conn, change_id, lock=True)
        if change is None:
            raise Problem(404, "change_missing", "Parameter change was not found.")
        if change["state"] == ChangeState.VOID:
            raise Problem(409, "change_void", "This change was already voided by an earlier unblinding.")
        if change["unblinded_at"] is not None:
            raise Problem(409, "already_unblinded", "Retest conclusions for this change were already collected.")
        dataset = datasets.retrieve(conn, change["dataset_id"])
        sample_ids = [row["id"] for row in dataset["rows"]]
        # These lamps are unblinded permanently, whichever batch they appear in later.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (BLIND_REGISTRY_LOCK,))
        parameter_changes.insert_unblinded(conn, change_id, sample_ids)
        if change["state"] == ChangeState.LOCKED:
            # Unblinded before certification: the whole validation must restart
            # with a fresh blind batch.
            parameter_changes.void(conn, change_id, actor_id)
            outcome = "voided"
        else:
            # Certified before unblinding: the certificate stays valid.
            parameter_changes.mark_unblinded(conn, change_id, actor_id)
            outcome = "certificate_intact"
        audit.record(conn, actor_id, "parameter_change.unblinded", change_id,
                     {"outcome": outcome, "lamps": len(sample_ids)})
        return detail(conn, change_id)


def certify(change_id, actor_id):
    with pool.connection() as conn:
        change = parameter_changes.retrieve(conn, change_id, lock=True)
        if change is None:
            raise Problem(404, "change_missing", "Parameter change was not found.")
        if change["state"] == ChangeState.CERTIFIED:
            # Retry of a finished certification: read the certificate back
            # instead of switching parameters again.
            return parameter_changes.certificate_for(conn, change_id)
        if change["state"] == ChangeState.VOID:
            raise Problem(
                409, "change_void",
                "The blind samples were unblinded before certification. Replace the batch and re-validate the whole change.",
            )
        if change["retest_recorded_at"] is None:
            raise Problem(409, "retest_missing", "Independent retest verdicts are required before certification.")
        gate = revalidation.evaluate_gate(
            change["baseline_screening"], change["proposed_screening"],
            _faulty_ids(change["retest_verdicts"]),
        )
        if not gate["passes"]:
            failed = [name for name, passed in gate["checks"].items() if not passed]
            raise Problem(409, "revalidation_gate_not_met",
                          f"Blind validation failed: {', '.join(failed)}.")
        dataset = datasets.retrieve(conn, change["dataset_id"])
        evidence = {
            "dataset_id": str(change["dataset_id"]),
            "dataset_sha256": dataset["checksum"],
            "sample_count": dataset["row_count"],
            "base_parameters": change["base_parameters"],
            "proposed_parameters": change["proposed_parameters"],
            "comparison": gate,
            "screening_flags": {
                "baseline": change["baseline_screening"]["flags"],
                "proposed": change["proposed_screening"]["flags"],
            },
            "retest_verdicts": change["retest_verdicts"],
            "retest_recorded_by": str(change["retest_recorded_by"]),
            "retest_recorded_at": change["retest_recorded_at"].isoformat(),
        }
        parameter_changes.certify(conn, change_id)
        parameter_changes.insert_certificate(conn, change_id, evidence, actor_id)
        audit.record(conn, actor_id, "parameter_change.certified", change_id,
                     {"proposed_parameters": change["proposed_parameters"],
                      "missed": gate["proposed"]["missed"], "false_alarms": gate["proposed"]["false_alarms"]})
        return parameter_changes.certificate_for(conn, change_id)


def certificate(change_id):
    with pool.connection() as conn:
        change = parameter_changes.retrieve(conn, change_id)
        if change is None:
            raise Problem(404, "change_missing", "Parameter change was not found.")
        certificate = parameter_changes.certificate_for(conn, change_id)
    if certificate is None:
        raise Problem(409, "certificate_missing", "This parameter change has no certificate.")
    return certificate

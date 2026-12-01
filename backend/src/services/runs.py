from src.cache import wake_worker
from src.database import pool
from src.domain.contract import Parameters
from src.errors import Problem
from src.models import audit, datasets, parameter_changes, runs


def submit(data, actor_id, key):
    with pool.connection() as conn:
        if datasets.retrieve(conn, data.dataset_id) is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        # Queued runs keep the parameters locked at enqueue time; only new
        # submissions pick up a freshly certified parameter set.
        parameters = data.parameters.model_dump() if data.parameters is not None else None
        if parameters is None:
            parameters = parameter_changes.current_parameters(conn) or Parameters().model_dump()
        run, created = runs.enqueue(conn, data.dataset_id, parameters, actor_id, key)
        if run["dataset_id"] != data.dataset_id or run["parameters"] != parameters:
            raise Problem(409, "request_key_conflict", "Use a different idempotency key for this run.")
        if created:
            audit.record(conn, actor_id, "run.queued", run["id"], {"dataset_id": str(data.dataset_id)})
    if created:
        wake_worker()
    return run


def detail(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    return run


def list_runs(state, limit, offset):
    with pool.connection() as conn:
        return runs.latest(conn, state.value if state else None, limit, offset)

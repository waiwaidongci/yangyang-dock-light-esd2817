from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = ("id, dataset_id, state, base_parameters, proposed_parameters, "
           "retest_recorded_at, unblinded_at, created_at, certified_at, voided_at")


def create(conn, dataset_id, base, proposed, baseline_screening, proposed_screening, actor_id):
    return conn.execute(
        f"""INSERT INTO parameter_changes
        (id,dataset_id,base_parameters,proposed_parameters,baseline_screening,proposed_screening,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {SUMMARY}""",
        (uuid4(), dataset_id, Jsonb(base), Jsonb(proposed),
         Jsonb(baseline_screening), Jsonb(proposed_screening), actor_id),
    ).fetchone()


def pending(conn):
    return conn.execute(f"SELECT {SUMMARY} FROM parameter_changes WHERE state='locked'").fetchone()


def retrieve(conn, change_id, lock=False):
    suffix = " FOR UPDATE OF c" if lock else ""
    return conn.execute(
        f"""SELECT c.*, u.username AS creator FROM parameter_changes c
        JOIN users u ON u.id=c.created_by WHERE c.id=%s{suffix}""", (change_id,),
    ).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM parameter_changes ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def record_retest(conn, change_id, verdicts, actor_id):
    return conn.execute(
        f"""UPDATE parameter_changes SET retest_verdicts=%s, retest_recorded_by=%s, retest_recorded_at=now()
        WHERE id=%s AND state='locked' AND retest_verdicts IS NULL RETURNING {SUMMARY}""",
        (Jsonb(verdicts), actor_id, change_id),
    ).fetchone()


def certify(conn, change_id):
    return conn.execute(
        f"UPDATE parameter_changes SET state='certified', certified_at=now() "
        f"WHERE id=%s AND state='locked' RETURNING {SUMMARY}",
        (change_id,),
    ).fetchone()


def void(conn, change_id, actor_id):
    return conn.execute(
        f"""UPDATE parameter_changes SET state='void', voided_at=now(), unblinded_by=%s, unblinded_at=now()
        WHERE id=%s AND state='locked' RETURNING {SUMMARY}""",
        (actor_id, change_id),
    ).fetchone()


def mark_unblinded(conn, change_id, actor_id):
    return conn.execute(
        "UPDATE parameter_changes SET unblinded_by=%s, unblinded_at=now() "
        "WHERE id=%s AND unblinded_at IS NULL RETURNING id",
        (actor_id, change_id),
    ).fetchone()


def insert_certificate(conn, change_id, evidence, actor_id):
    return conn.execute(
        """INSERT INTO parameter_certificates(id,change_id,evidence,issued_by)
        VALUES (%s,%s,%s,%s) ON CONFLICT(change_id) DO NOTHING RETURNING id""",
        (uuid4(), change_id, Jsonb(evidence), actor_id),
    ).fetchone()


def certificate_for(conn, change_id):
    return conn.execute(
        """SELECT c.id, c.change_id, c.evidence, c.issued_at, u.username AS issued_by
        FROM parameter_certificates c JOIN users u ON u.id=c.issued_by WHERE c.change_id=%s""",
        (change_id,),
    ).fetchone()


def current_parameters(conn):
    """Parameters certified for subsequent batches, newest certification first."""
    row = conn.execute(
        "SELECT proposed_parameters FROM parameter_changes "
        "WHERE state='certified' ORDER BY certified_at DESC, id DESC LIMIT 1"
    ).fetchone()
    return row["proposed_parameters"] if row else None


def unblinded_overlap(conn, sample_ids, limit=5):
    rows = conn.execute(
        "SELECT sample_id FROM unblinded_lamps WHERE sample_id = ANY(%s) ORDER BY sample_id LIMIT %s",
        (sample_ids, limit),
    ).fetchall()
    return [row["sample_id"] for row in rows]


def insert_unblinded(conn, change_id, sample_ids):
    conn.execute(
        "INSERT INTO unblinded_lamps(sample_id,change_id) "
        "SELECT sample_id, %s FROM unnest(%s) AS t(sample_id) ON CONFLICT DO NOTHING",
        (change_id, sample_ids),
    )

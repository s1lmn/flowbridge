from datetime import UTC, datetime, timedelta
from math import ceil

from psycopg import Connection

from .workflow import Invalid


def metrics(conn: Connection[dict], days: int) -> dict:
    until = datetime.now(UTC)
    start = until - timedelta(days=days)
    count = 12 if days == 1 else 7
    width = (until - start) / count
    values = conn.execute(
        """SELECT floor(extract(epoch FROM created_at-%s)/%s)::int AS bucket,
        count(*) AS total,count(*) FILTER(WHERE state='succeeded') AS delivered,
        count(*) FILTER(WHERE state IN ('dead','review')) AS failed
        FROM run WHERE created_at>=%s AND created_at<%s GROUP BY bucket""",
        (start, width.total_seconds(), start, until),
    ).fetchall()
    chart: list[dict] = []
    for i in range(count):
        v = next(
            (v for v in values if v["bucket"] == i), {"bucket": i, "total": 0, "delivered": 0, "failed": 0}
        )
        chart.append({**v, "start": start + width * i, "end": start + width * (i + 1)})
    p95row = conn.execute(
        """SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM finished-created_at)*1000) AS p95
        FROM run WHERE created_at>=%s AND created_at<%s AND state='succeeded'""",
        (start, until),
    ).fetchone()
    assert p95row is not None
    p95 = p95row["p95"]
    summary = {key: sum(v[key] for v in chart) for key in ("total", "delivered", "failed")}
    common = conn.execute(
        """SELECT
        (SELECT count(*) FROM run WHERE state IN ('working','queued','waiting')) AS backlog,
        (SELECT count(*) FROM northline.receipt WHERE target='crm') AS receipts,
        (SELECT count(*) FROM dead_letter WHERE closed IS NULL) AS open_letters,
        (SELECT max(created_at) FROM audit_event WHERE action='alert:3' AND created_at>%s) AS alert""",
        (start,),
    ).fetchone()
    assert common is not None
    return {
        **summary,
        **common,
        "chart": chart,
        "start": start,
        "end": until,
        "p95_ms": ceil(p95) if p95 is not None else None,
    }


def runs(
    conn: Connection[dict],
    state: str,
    query: str,
    start: datetime | None,
    end: datetime | None,
    offset: int = 0,
    limit: int = 50,
) -> dict:
    cond = ["true"]
    args: list[object] = []
    if state:
        conditions = {"incidents": ["dead", "review"], "active": ["queued", "waiting", "working"]}
        cond.append("r.state=ANY(%s)")
        args.append(conditions.get(state, [state]))
    if query:
        cond.append("(r.event_id ILIKE %s OR r.id::text ILIKE %s OR r.source ILIKE %s)")
        args.extend([f"%{query}%"] * 3)
    for bound, op in [(start, ">="), (end, "<")]:
        if bound:
            if bound.tzinfo is None:
                raise Invalid("Нужно указать часовой пояс")
            cond.append("r.created_at" + op + "%s")
            args.append(bound)
    where = " AND ".join(cond)
    count = conn.execute("SELECT count(*) AS n FROM run r WHERE " + where, args).fetchone()
    assert count is not None
    total = count["n"]
    rows = conn.execute(
        """SELECT r.id,r.event_id,r.source,r.state,r.version,r.position,r.created_at,r.reason,
        round(extract(epoch FROM (r.finished-r.created_at))*1000) AS duration_ms,
        s.definition->>'kind' AS kind,s.definition->>'target' AS target,
        w.title,o.attempt,o.next_at,d.id AS letter_id,d.review
        FROM run r JOIN workflow w USING(source)
        JOIN step s ON (s.source,s.version,s.position)=(r.source,r.version,r.position)
        JOIN outbox o ON (o.run_id,o.position)=(r.id,r.position)
        LEFT JOIN dead_letter d ON d.outbox_id=o.id AND d.closed IS NULL
        WHERE """
        + where
        + " ORDER BY r.created_at DESC,r.id LIMIT %s OFFSET %s",
        (*args, limit, offset),
    ).fetchall()
    return {"items": rows, "total": total, "offset": offset}

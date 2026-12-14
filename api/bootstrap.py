"""Deterministic identities and volumes. Actual receipt counts, actual step durations."""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx

from . import engine
from .connectors import probe
from .db import CONNECTIONS, MOCK, audit, connect, migrate, provision
from .workflow import SAMPLE, publish, template


def init() -> None:
    migrate()
    with connect() as conn:
        for source in ("orders", "archive"):
            if not conn.execute("SELECT 1 FROM workflow WHERE source=%s", (source,)).fetchone():
                publish(conn, "demo", source, template(source == "archive"))


def seed() -> None:
    with connect() as conn:
        if conn.execute("SELECT 1 FROM audit_event WHERE action='seeded'").fetchone():
            return
    for _ in range(40):
        try:
            if httpx.get(MOCK + "/health", timeout=1, trust_env=False).is_success:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError("Start the simulator first")
    for key, *_ in CONNECTIONS:
        with connect() as conn:
            status = probe(conn, key)
            conn.execute("UPDATE connection SET status=%s,last_test=now() WHERE id=%s", (status, key))
    now = datetime.now(UTC)
    records: list[tuple] = []
    # Six rolling days, then twelve two-hour buckets. No faked provider responses.
    groups = [(24 * 60 * (6 - i), 24 * 60, v) for i, v in enumerate([12, 16, 9, 20, 14, 18])]
    groups += [(120 * (11 - i), 120, v) for i, v in enumerate([4, 7, 5, 9, 6, 8, 13, 8, 12, 10, 15, 11])]
    for block, (offset, width, count) in enumerate(groups):
        for idx in range(count):
            number = 10001 + len(records)
            case = "ok"
            if idx == 0 and block in (1, 6, 12, 15, 17):
                case = "reject"
            if idx == 2 and block in (8, 16):
                case = "recover"
            if idx == 1 and block == 17:
                case = "disconnect"
            if idx == count - 2 and block == 17:
                case = "reject"
            ref = f"demo-{number}"
            data = {**SAMPLE, "order_id": f"NL-{number}", "qty": str(1 + number % 4)}
            with connect() as conn:
                rid = engine.accept(conn, "orders", ref, data, case)["correlation_id"]
            records.append((rid, now - timedelta(minutes=offset + width * (count - idx - 0.5) / count)))
    with ThreadPoolExecutor(max_workers=6) as workers:
        for _ in range(400):
            ids = engine.reserve(36)
            if ids:
                list(workers.map(engine.execute, ids))
                continue
            with connect() as conn:
                if not conn.execute(
                    "SELECT 1 FROM run WHERE state IN ('working','waiting','queued') LIMIT 1"
                ).fetchone():
                    break
            time.sleep(0.08)
        else:
            raise RuntimeError("Seed did not reach terminal states")
    with connect() as conn:
        for rid, anchor in records:
            delta = (
                anchor
                - conn.execute("SELECT created_at FROM run WHERE id=%s", (rid,)).fetchone()["created_at"]
            )
            conn.execute("UPDATE incoming_event SET received=received+%s WHERE id=%s", (delta, rid))
            conn.execute(
                "UPDATE run SET created_at=created_at+%s,finished=finished+%s WHERE id=%s",
                (delta, delta, rid),
            )
            conn.execute(
                "UPDATE step_attempt a SET started=started+%s FROM outbox o WHERE o.id=a.outbox_id AND o.run_id=%s",
                (delta, rid),
            )
            conn.execute(
                "UPDATE dead_letter d SET created_at=created_at+%s FROM outbox o WHERE o.id=d.outbox_id AND o.run_id=%s",
                (delta, rid),
            )
        audit(conn, "demo", "seeded", str(len(records)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["provision", "init", "seed"])
    args = parser.parse_args()
    {"provision": provision, "init": init, "seed": seed}[args.stage]()

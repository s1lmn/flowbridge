"""Measure actual HTTP latency. The load DB and API must be dedicated to this run."""

import hmac
import importlib.metadata as md
import json
import os
import platform
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from math import ceil
from pathlib import Path

import httpx

from api import db
from api.workflow import SAMPLE

if db.DATABASE != "flowbridge_load":
    raise SystemExit("Refusing to run outside the isolated flowbridge_load database")
key = (db.DATA / "webhook.key").read_bytes().strip()
client = httpx.Client(
    base_url="http://api:8181" if db.DOCKER else "http://127.0.0.1:8181", trust_env=False, timeout=15
)
with db.connect() as conn:
    if conn.execute("SELECT 1 FROM incoming_event LIMIT 1").fetchone():
        raise SystemExit("Load DB not empty. Use a fresh isolated volume.")
    pg = conn.execute("SHOW server_version").fetchone()["server_version"]
limit = time.monotonic() + 45
while time.monotonic() < limit:
    try:
        if client.get("/v1/health").is_success:
            break
    except httpx.HTTPError:
        pass
    time.sleep(0.25)
else:
    raise SystemExit("Isolated load API not ready")


def send(index):
    data = {**SAMPLE, "order_id": f"NL-{20000 + index}"}
    if index >= 1000:
        data.pop("qty")
    body = db.canonical({"event_id": f"load-{index}", "payload": data})
    stamp = str(int(time.time()))
    signature = hmac.digest(key, f"orders.{stamp}.".encode() + body, "sha256").hex()
    start = time.perf_counter()
    response = client.post(
        "/v1/inbox/orders",
        content=body,
        headers={"X-Signature": signature, "X-Timestamp": stamp, "Content-Type": "application/json"},
    )
    elapsed = (time.perf_counter() - start) * 1000
    response.raise_for_status()
    return elapsed, response.json()["duplicate"]


start = datetime.now(UTC)
started = time.monotonic()
with ThreadPoolExecutor(max_workers=10) as workers:
    sample = list(workers.map(send, range(1000)))
    accepted = time.monotonic() - started
    collisions = list(workers.map(send, [0] * 100))
    malformed = list(workers.map(send, range(1000, 1020)))
latencies = sorted(s[0] for s in sample)
limit = started + 480
while time.monotonic() < limit:
    with db.connect() as conn:
        statuses = {
            r["state"]: r["n"] for r in conn.execute("SELECT state,count(*) AS n FROM run GROUP BY state")
        }
    if not any(statuses.get(k) for k in ["working", "queued", "waiting"]):
        break
    time.sleep(0.6)
with db.connect() as conn:
    receipts = {
        r["target"]: r["n"]
        for r in conn.execute("SELECT target,count(*) AS n FROM northline.receipt GROUP BY target")
    }
    repeats = conn.execute(
        "SELECT count(*) AS n FROM northline.receipt WHERE business_key='NL-20000' AND target='crm'"
    ).fetchone()["n"]
    valid = conn.execute(
        "SELECT count(*) AS n FROM run WHERE state='succeeded' AND substring(event_id FROM 6)::int<1000"
    ).fetchone()["n"]
    invalid = conn.execute(
        "SELECT count(*) AS n FROM run WHERE state='dead' AND position=0 AND substring(event_id FROM 6)::int>=1000"
    ).fetchone()["n"]
cpu = platform.machine()
if Path("/proc/cpuinfo").exists():
    cpu = next(
        (
            ln.split(":")[1].strip()
            for ln in Path("/proc/cpuinfo").read_text().splitlines()
            if ln.startswith("model name")
        ),
        cpu,
    )
report = {
    "started_utc": start.isoformat(),
    "cpu": cpu,
    "logical_cpus_visible": os.cpu_count(),
    "ram_gib_visible": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024**3), 1),
    "postgres": pg,
    "python": platform.python_version(),
    "packages": {k: md.version(k) for k in ["fastapi", "uvicorn", "celery", "psycopg", "httpx"]},
    "path": "POST /v1/inbox/orders, HMAC, localhost / isolated Compose API; excludes UI proxy",
    "concurrency": 10,
    "valid_requests": len(sample),
    "100_repeats_recognized": sum(s[1] for s in collisions),
    "crm_rows_for_repeated_order": repeats,
    "invalid_requests": len(malformed),
    "intake_seconds": round(accepted, 2),
    "receipt_latency_ms": {
        f"p{p}": round(latencies[ceil(len(sample) * p / 100) - 1], 2) for p in [50, 95, 99, 100]
    },
    "total_seconds_with_queue": round(time.monotonic() - started, 2),
    "states": statuses,
    "receipts": receipts,
    "valid_succeeded": valid,
    "invalid_stopped_at_mapping": invalid,
}
print(json.dumps(report, indent=2), flush=True)
if (
    valid != 1000
    or invalid != 20
    or repeats != 1
    or report["100_repeats_recognized"] != 100
    or receipts != {"crm": 1000, "warehouse": 1000, "notify": 1000}
    or report["receipt_latency_ms"]["p95"] > 500
):
    raise SystemExit("Acceptance threshold not met")

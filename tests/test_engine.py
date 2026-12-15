import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from api import engine
from api.connectors import retry_after
from api.db import connect
from api.workflow import SAMPLE, Draft, Invalid, preview, publish, template


def submit(name="test-id", scenario="ok", source="orders", payload=None):
    with connect() as db:
        return engine.accept(db, source, name, SAMPLE if payload is None else payload, scenario)[
            "correlation_id"
        ]


def all_rows(sql, *params):
    with connect() as db:
        return db.execute(sql, params).fetchall()


def one(sql, *params):
    return all_rows(sql, *params)[0]


def receipts(target="crm"):
    return one("SELECT count(*) AS n FROM northline.receipt WHERE target=%s", target)["n"]


def state(rid):
    return one("SELECT state FROM run WHERE id=%s", rid)["state"]


def drain(seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        jobs = engine.reserve()
        for job in jobs:
            engine.execute(job)
        if not jobs:
            if not all_rows("SELECT 1 FROM outbox WHERE status IN ('ready','sent','leased') LIMIT 1"):
                return
            time.sleep(0.03)
    pytest.fail("queue did not drain")


def test_one_hundred_parallel_repeats():
    original = submit()
    with ThreadPoolExecutor(max_workers=10) as pool:
        assert set(pool.map(lambda _: submit(), range(100))) == {original}
    drain()
    assert state(original) == "succeeded"
    assert receipts() == receipts("notify") == receipts("warehouse") == 1
    with pytest.raises(Invalid):
        submit(payload={**SAMPLE, "qty": 7})


def test_atomic_rollback():
    with pytest.raises(RuntimeError), connect() as db:
        engine.accept(db, "orders", "test-id", SAMPLE)
        raise RuntimeError("simulated transaction failure")
    assert not all_rows("SELECT * FROM outbox") and not all_rows("SELECT * FROM incoming_event")


@pytest.mark.parametrize(("scenario", "code"), [("recover", 500), ("rate", 429), ("slow", None)])
def test_transient_warehouse_and_timeout(scenario, code):
    rid = submit(scenario=scenario)
    start = time.monotonic()
    drain()
    assert time.monotonic() - start >= 1
    assert state(rid) == "succeeded"
    assert receipts() == receipts("warehouse") == receipts("notify") == 1
    assert one("SELECT code FROM step_attempt WHERE state='retry'")["code"] == code
    assert retry_after("3") == 3 and retry_after("invalid") == 0


def test_replay_resumes_failed_step_only():
    rid = submit(scenario="reject")
    drain()
    assert state(rid) == "dead" and receipts() == 0 and receipts("warehouse") == 1
    lid = one("SELECT id FROM dead_letter")["id"]
    with connect() as conn:
        diff = engine.comparison(engine.letter(conn, lid))
        assert diff["position"] == 2 and diff["before"]["qty"] == "2" and diff["after"]["qty"] == 2
        engine.replay(conn, lid, "operator", True)
    with pytest.raises(Invalid), connect() as conn:
        engine.replay(conn, lid, "operator", True)
    drain()
    assert state(rid) == "succeeded" and receipts() == receipts("warehouse") == 1


def test_backoff_limit_and_version_pinning():
    first = submit(scenario="permanent")
    with connect() as conn:
        publish(conn, "admin", "orders", template().model_copy(update={"base_version": 1, "max_attempts": 1}))
    second = submit("test-next", "permanent")
    drain()
    assert state(first) == state(second) == "dead"
    assert one("SELECT attempt FROM outbox WHERE run_id=%s AND position=1", first)["attempt"] == 3
    assert one("SELECT attempt FROM outbox WHERE run_id=%s AND position=1", second)["attempt"] == 1
    assert receipts() == 0


def test_real_worker_death_after_commit():
    rid = submit()
    for _ in range(2):
        engine.execute(engine.reserve()[0])
    job = engine.reserve()[0]
    # A real child process exits after the provider commits, before acknowledging the lease.
    test = "from api.engine import execute; import os,sys; execute(int(sys.argv[1]),lambda: os._exit(69))"
    child = subprocess.run([sys.executable, "-c", test, str(job)], env=os.environ.copy(), timeout=10)
    assert child.returncode == 69 and state(rid) == "working" and receipts() == 1
    with connect() as db:
        db.execute("UPDATE outbox SET lease_until=now() WHERE id=%s", (job,))
    assert engine.recover() == 1 and state(rid) == "review"
    with connect() as db:
        lid = db.execute("SELECT id FROM dead_letter").fetchone()["id"]
        assert engine.reconcile(db, lid, "operator") == "confirmed"
    engine.execute(job)
    drain()
    assert state(rid) == "succeeded" and receipts() == receipts("notify") == 1


def test_legacy_key_reconciliation_and_ambiguity():
    first = submit("test-first", "disconnect", "archive")
    drain()
    # Even one matching row cannot identify the operation in a legacy archive.
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "manual"
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    drain()
    assert state(first) == "review" and receipts("legacy") == 1 and receipts("notify") == 0
    second = submit("test-second", "disconnect", "archive")
    drain()
    with connect() as db:
        assert engine.reconcile(db, 2, "operator") == "manual"
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 2, "operator")
    assert state(second) == "review" and receipts("legacy") == 2


def test_dropped_dispatch_hint_recovers_and_duplicate_hints_do_not_claim_twice():
    rid = submit()
    job = engine.reserve()[0]
    with connect() as db:
        db.execute("UPDATE outbox SET lease_until=now() WHERE id=%s", (job,))
    assert engine.reserve() == [job]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(engine.execute, [job] * 5))
    drain()
    assert state(rid) == "succeeded" and receipts() == 1
    assert len(all_rows("SELECT * FROM step_attempt WHERE outbox_id=%s", job)) == 1


def test_invalid_and_expiry():
    for i in range(3):
        submit(f"test-bad-{i}", payload={"qty": -1, "sku": "SKU-42", "order_id": "NL-203"})
    drain()
    assert receipts("warehouse") == 0
    assert len(all_rows("SELECT id FROM dead_letter")) == 3
    assert len(all_rows("SELECT id FROM audit_event WHERE action='alert:3'")) == 1
    with connect() as db:
        db.execute("UPDATE incoming_event SET received=now()-interval '8 days'")
        assert engine.purge(db) == 3
    assert not all_rows("SELECT id FROM incoming_event WHERE raw_encrypted IS NOT NULL")


def test_schedule_filter_delay_and_condition():
    draft = template().model_dump(exclude_none=True)
    draft["every_minutes"] = 2
    draft["steps"][1:1] = [{"kind": "delay", "seconds": 1}, {"kind": "condition", "threshold": 5}]
    with connect() as db:
        publish(db, "admin", "batch", Draft.model_validate(draft))
        db.execute("UPDATE workflow SET next_tick=now()-interval '1 min' WHERE source='batch'")
    assert engine.tick() == 1 and engine.tick() == 0
    drain()
    assert receipts() == 1 and receipts("warehouse") == 0
    draft["steps"][1:3] = [{"kind": "filter", "threshold": 3}]
    with connect() as db:
        publish(db, "admin", "filtered", Draft.model_validate(draft))
    rid = submit(source="filtered")
    drain()
    assert state(rid) == "filtered" and receipts() == 1


def test_defaults_preview_and_no_side_effect():
    original = template()
    view = preview(original.model_copy(update={"sample": {k: v for k, v in SAMPLE.items() if k != "amount"}}))
    assert view["after"]["amount"] == 0 and view["after"]["currency"] == "RUB"
    assert view["after"]["qty"] == 2 and receipts() == 0
    with pytest.raises(Invalid):
        preview(original.model_copy(update={"sample": {"email": "private"}}))


def test_same_order_from_another_operation_cannot_confirm_an_unsent_step():
    """The CRM has exactly one identical order, but for a different operation."""
    previous = submit("test-earlier")
    drain()
    assert state(previous) == "succeeded"
    rid = submit("test-new")
    for _ in range(2):
        engine.execute(engine.reserve()[0])
    job = engine.reserve()[0]
    assert engine.claim(job)  # worker stops *before* this CRM delivery
    with connect() as db:
        db.execute("UPDATE outbox SET lease_until=now() WHERE id=%s", (job,))
    assert engine.recover() == 1
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "manual"
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    drain()
    assert state(rid) == "review"
    assert receipts() == receipts("notify") == 1  # only the earlier run was delivered


def test_no_receipt_allows_controlled_retry_only_after_reconciliation():
    rid = submit("test-interrupted")
    for _ in range(2):
        engine.execute(engine.reserve()[0])
    job = engine.reserve()[0]
    leased = engine.claim(job)
    assert leased
    with connect() as db:
        db.execute("UPDATE outbox SET lease_until=now() WHERE id=%s", (job,))
    assert engine.recover() == 1
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "missing"
        engine.replay(db, 1, "operator")
    drain()
    assert (
        one("SELECT operation_key FROM outbox WHERE id=%s", job)["operation_key"] == leased["operation_key"]
    )
    assert state(rid) == "succeeded"
    assert receipts("warehouse") == receipts() == receipts("notify") == 1


def test_concurrent_reconciliation_advances_once():
    rid = submit("test-compete", "disconnect")
    drain()

    def compare(_):
        try:
            with connect() as db:
                return engine.reconcile(db, 1, "operator")
        except Invalid as exc:
            assert exc.status == 404
            return "already-resolved"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(compare, range(4)))
    assert sorted(outcomes) == ["already-resolved"] * 3 + ["confirmed"]
    drain()
    assert state(rid) == "succeeded"
    assert receipts() == receipts("notify") == 1
    assert len(all_rows("SELECT 1 FROM audit_event WHERE action='reconcile.confirmed'")) == 1


@pytest.mark.parametrize(
    "lookup", [[], {"count": False}, {"count": 0, "matches": False}, {"count": 1, "matches": True}]
)
def test_incomplete_receipt_does_not_authorise_confirmation_or_replay(monkeypatch, lookup):
    import httpx

    rid = submit("test-lookup", "disconnect")
    drain()
    response = httpx.Response(200, json=lookup, request=httpx.Request("POST", "http://local.test"))
    monkeypatch.setattr(engine, "local", lambda *args: response)
    with pytest.raises(Invalid) as failure, connect() as db:
        engine.reconcile(db, 1, "operator")
    assert failure.value.status == 503
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    assert state(rid) == "review" and receipts() == 1 and receipts("notify") == 0


def test_receipt_key_alone_never_confirms_changed_content():
    rid = submit("test-different-data", "disconnect")
    drain()
    with connect() as db:
        db.execute("UPDATE northline.receipt SET fingerprint='changed' WHERE target='crm'")
    # The HTTP recipient reads from its own connection after commit.
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "manual"
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    assert state(rid) == "review" and receipts() == 1 and receipts("notify") == 0


def test_stop_before_dispatch_to_legacy_never_uses_an_older_matching_receipt():
    previous = submit("test-previous", "ok", "archive")
    drain()
    assert state(previous) == "succeeded"
    rid = submit("test-later", "ok", "archive")
    for _ in range(2):
        engine.execute(engine.reserve()[0])
    job = engine.reserve()[0]
    assert engine.claim(job)
    with connect() as db:
        db.execute("UPDATE outbox SET lease_until=now() WHERE id=%s", (job,))
    assert engine.recover() == 1
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "manual"
    drain()
    assert state(rid) == "review" and receipts("legacy") == receipts("notify") == 1


def test_pending_response_requires_independent_lookup_before_notification():
    rid = submit("test-pending", "pending")
    drain()
    assert state(rid) == "review"
    assert receipts() == receipts("warehouse") == 1 and receipts("notify") == 0
    assert one("SELECT code FROM step_attempt WHERE state='review'")["code"] == 202
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "confirmed"
    drain()
    assert state(rid) == "succeeded"
    assert receipts() == receipts("warehouse") == receipts("notify") == 1


@pytest.mark.parametrize(
    ("code", "receipt"),
    [
        (200, None),
        (200, {}),
        (204, {}),
        (202, {}),
        (200, {"stored": 1}),
        (201, {"stored": False}),
        (201, {"operation_key": "unrelated"}),
        (200, {"fingerprint": "other"}),
    ],
)
def test_incomplete_or_wrong_direct_receipt_stops_downstream(monkeypatch, code, receipt):
    import httpx

    original = engine.local

    def incomplete(operation, target, payload):
        response = original(operation, target, payload)
        if target != "crm" or operation != "deliver":
            return response
        if receipt is None:
            return httpx.Response(code, content=b"not a receipt")
        return httpx.Response(code, json={**response.json(), **receipt} if receipt or code != 200 else {})

    monkeypatch.setattr(engine, "local", incomplete)
    rid = submit("test-incomplete")
    drain()
    assert state(rid) == "review"
    assert receipts() == 1 and receipts("notify") == 0
    with connect() as db:
        assert engine.reconcile(db, 1, "operator") == "confirmed"
    drain()
    assert receipts() == receipts("notify") == 1


@pytest.mark.parametrize("count", [0, 1])
def test_pending_lookup_neither_confirms_nor_unlocks_retry(monkeypatch, count):
    import httpx

    rid = submit("test-intake", "pending")
    drain()
    pending = httpx.Response(
        202,
        json={"count": count, "matches": bool(count), "same_operation": bool(count)},
        request=httpx.Request("POST", "http://local.test"),
    )
    monkeypatch.setattr(engine, "local", lambda *args: pending)
    with pytest.raises(Invalid) as failure, connect() as db:
        engine.reconcile(db, 1, "operator")
    assert failure.value.status == 503
    with pytest.raises(Invalid), connect() as db:
        engine.replay(db, 1, "operator")
    assert state(rid) == "review" and receipts() == 1 and receipts("notify") == 0

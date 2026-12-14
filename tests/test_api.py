import hmac
import json
import time

import httpx
from fastapi.testclient import TestClient

from api import connectors
from api.db import DATA, connect
from api.main import app
from api.workflow import SAMPLE, template
from tests.test_engine import drain, one, receipts, state


def authenticate(role="admin"):
    client = TestClient(app, base_url="http://127.0.0.1:3181")
    result = client.post(
        "/v1/session", headers={"X-FlowBridge": "local"}, json={"role": role, "password": role + "-local"}
    )
    assert result.status_code == 200 and "HttpOnly" in result.headers["set-cookie"]
    client.headers.update({"X-CSRF-Token": result.json()["csrf"]})
    return client


def signed(client, event_id="evt-001", source="orders", payload=None, stamp=None):
    body = json.dumps({"event_id": event_id, "payload": payload or SAMPLE}).encode()
    timestamp = str(stamp or int(time.time()))
    key = (DATA / "webhook.key").read_bytes().strip()
    signature = hmac.digest(key, f"{source}.{timestamp}.".encode() + body, "sha256").hex()
    return client.post(
        "/v1/inbox/" + source,
        content=body,
        headers={"X-Timestamp": timestamp, "X-Signature": signature, "Content-Type": "application/json"},
    )


def test_ingress_signature_dedup_and_redaction(caplog):
    client = authenticate()
    probe = "NOT-IN-API-OR-LOGS-938"
    payload = {**SAMPLE, "email": probe, "authorization": probe, "password": probe}
    assert signed(client, stamp=1100000000).status_code == 401
    assert (
        client.post(
            "/v1/inbox/orders",
            content="{}",
            headers={"X-Timestamp": str(int(time.time())), "X-Signature": "0" * 64},
        ).status_code
        == 401
    )
    result = signed(client, payload=payload)
    assert result.status_code == 202 and receipts() == 0
    rid = result.json()["correlation_id"]
    assert signed(client, payload=payload).json() == {"correlation_id": rid, "duplicate": True}
    assert signed(client, payload={**payload, "qty": 3}).status_code == 409
    drain()
    assert receipts() == 1 and state(rid) == "succeeded"
    assert probe.encode() not in one("SELECT raw_encrypted FROM incoming_event")["raw_encrypted"]
    for path in (
        "audit",
        "runs",
        "runs/" + rid + "/steps",
        "metrics",
        "connections",
        "export.csv",
        "n8n/executions",
    ):
        r = client.get("/v1/" + path)
        assert (
            r.status_code == 200
            and probe not in r.text
            and (DATA / "webhook.key").read_text().strip() not in r.text
        )
    assert probe not in caplog.text
    assert client.delete("/v1/runs/" + rid + "/payload").status_code == 200
    after = client.get("/v1/runs/" + rid + "/steps").json()
    assert after["run"]["purged"] and after["run"]["normalized"] is None
    assert all(s["snapshot"] is None for s in after["steps"])


def test_viewer_and_csrf():
    client = authenticate("viewer")
    data = template().model_dump(exclude_none=True)
    for path, payload in [
        ("workflows/x1/publish", data),
        ("dead-letters/1/replay", {}),
        ("connections/crm/revoke", {}),
        ("demo", {}),
    ]:
        assert client.post("/v1/" + path, json=payload).status_code == 403
    assert client.get("/v1/export.csv").status_code == 403
    assert client.get("/v1/metrics").status_code == 200
    client.headers.pop("x-csrf-token")
    assert client.post("/v1/settings", json={"timezone": "UTC"}).status_code == 403
    assert client.get("/v1/runs", headers={"Origin": "https://unrelated.example"}).status_code == 403
    assert TestClient(app).get("/v1/runs").status_code == 401
    assert client.post("/v1/session", content="a" * 32769).status_code == 413


def test_connections_allowlist_and_n8n_fallback():
    client = authenticate()
    connections = client.get("/v1/connections").json()
    for item in connections:
        r = client.post("/v1/connections/" + item["id"] + "/test")
        assert r.status_code == 200
        assert r.json()["status"] == ("fallback" if item["id"] == "n8n" else "online")
    assert client.get("/v1/n8n/executions").json()["mode"] == "local"
    assert client.post("/v1/connections/webhook/revoke").status_code == 200
    assert signed(client).status_code == 409
    assert client.post("/v1/connections/webhook/restore").status_code == 200
    assert signed(client).status_code == 202
    assert client.post("/v1/connections/crm/revoke").status_code == 200
    drain()
    assert receipts() == 0
    assert client.post("/v1/connections/crm/restore").status_code == 200
    assert client.post("/v1/dead-letters/1/replay", json={}).status_code == 200
    drain()
    assert receipts() == 1
    data = template().model_dump(exclude_none=True)
    data["steps"][1]["target"] = "https://example.com/"
    assert client.post("/v1/workflows/x1/publish", json=data).status_code == 422
    assert client.post("/v1/connections/unregistered/test").status_code == 409


def test_safe_n8n_projection(monkeypatch):
    from api.db import box

    def handler(req):
        assert str(req.url).startswith("http://127.0.0.1:5678/api/v1/executions?")
        assert req.headers["X-N8N-API-KEY"] == "local-test-value"
        assert req.url.params["includeData"] == "false"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": 32, "status": "success", "workflowId": "FB123", "secret": "not-shown"},
                    {"id": "unsafe", "workflowId": "?", "status": "foo"},
                ]
            },
        )

    monkeypatch.setattr(connectors, "client", httpx.Client(transport=httpx.MockTransport(handler)))
    with connect() as db:
        db.execute(
            "INSERT INTO encrypted_secret_ref VALUES ('test',%s)", (box().encrypt(b"local-test-value"),)
        )
        db.execute("UPDATE connection SET secret_ref='test' WHERE id='n8n'")
        data = connectors.executions(db)
        assert data["mode"] == "n8n" and len(data["items"]) == 1 and "not-shown" not in str(data)
        assert data["items"][0]["url"].endswith("/workflow/FB123/executions/32")
        db.execute("UPDATE connection SET secret_ref=NULL WHERE id='n8n'")
        db.execute("DELETE FROM encrypted_secret_ref WHERE id='test'")


def test_wizard_publish_cancel_and_reporting():
    client = authenticate()
    data = template().model_dump(exclude_none=True)
    publish = "/v1/workflows/new-northline/publish"
    data["sample"].pop("qty")
    assert client.post(publish, json=data).status_code == 422
    data["sample"]["qty"] = "5"
    assert client.post(publish.replace("publish", "dry-run"), json=data).json()["after"]["qty"] == 5
    assert client.post(publish, json=data).status_code == 200
    assert client.post(publish, json=data).status_code == 409
    rid = client.post("/v1/demo", json={"source": "new-northline", "scenario": "ok"}).json()["correlation_id"]
    assert client.post("/v1/runs/" + rid + "/cancel").status_code == 200
    assert client.post("/v1/runs/" + rid + "/cancel").status_code == 409
    r = client.post("/v1/demo", json={"scenario": "reject"})
    assert r.status_code == 202
    drain()
    stat = client.get("/v1/metrics?days=7").json()
    assert stat["failed"] == 1 and stat["open_letters"] == 1 and stat["backlog"] == 0
    assert len(stat["chart"]) == 7
    assert client.get("/v1/runs?state=incidents").json()["total"] == 1
    assert client.get("/v1/dead-letters/1").json()["can_replay"]
    assert client.post("/v1/dead-letters/1/replay", json={"repair": True}).status_code == 200
    drain()
    stat = client.get("/v1/metrics").json()
    assert stat["delivered"] == stat["receipts"] == 1 and stat["failed"] == 0
    assert client.get("/v1/runs?q=" + rid).json()["items"][0]["state"] == "cancelled"
    assert client.delete("/v1/session").status_code == 200
    assert client.get("/v1/session").status_code == 401


def test_foreign_receipt_demo_stays_in_review():
    client = authenticate()
    rid = client.post("/v1/demo", json={"scenario": "ambiguous"}).json()["correlation_id"]
    drain()
    assert state(rid) == "review"
    assert client.post("/v1/dead-letters/1/reconcile").json() == {"result": "manual"}
    assert client.post("/v1/dead-letters/1/replay", json={}).status_code == 409
    timeline = client.get("/v1/runs/" + rid + "/steps").json()
    assert "ключ операции другой" in timeline["run"]["reason"]
    assert receipts() == 1 and receipts("notify") == 0
    assert client.get("/v1/dead-letters/1").json()["can_replay"] is False

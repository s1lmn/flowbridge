"""Closed destination registry: no user-provided URLs, redirects or environment proxies."""

import hmac
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from psycopg import Connection

from .db import MOCK, N8N, canonical, connect, secret
from .simulator import TARGETS, stock
from .workflow import Invalid

client = httpx.Client(
    follow_redirects=False,
    trust_env=False,
    timeout=1.4,
    limits=httpx.Limits(max_connections=18, max_keepalive_connections=12),
)


def local(operation: str, target: str, data: dict) -> httpx.Response:
    if target not in TARGETS or operation not in {"deliver", "lookup", "ping"}:
        raise Invalid("Получатель недоступен")
    with connect() as conn:
        if not conn.execute("SELECT id FROM connection WHERE id=%s AND enabled", (target,)).fetchone():
            raise Invalid("Подключение отключено", 409)
        key = secret(conn, "service")
    path = f"/{operation}/{target}"
    body = canonical(data)
    headers = {
        "Content-Type": "application/json",
        "X-Local-Signature": hmac.digest(key, path.encode() + body, "sha256").hex(),
    }
    if operation == "deliver" and target != "legacy":
        headers["Idempotency-Key"] = data["key"]
    return client.post(MOCK + path, content=body, headers=headers)


def retry_after(header: str | None) -> float:
    if not header:
        return 0
    try:
        seconds = (
            float(int(header))
            if header.isdigit()
            else (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
        )
        return max(0, min(86400, seconds))
    except (ValueError, OverflowError, TypeError):
        return 0


def executions(conn: Connection[dict]) -> dict:
    fallback = {
        "mode": "local",
        "items": conn.execute(
            "SELECT id,source,state,created_at FROM run ORDER BY created_at DESC LIMIT 12"
        ).fetchall(),
    }
    row = conn.execute("SELECT enabled,secret_ref FROM connection WHERE id='n8n'").fetchone()
    if not row or not row["enabled"] or not row["secret_ref"]:
        return {**fallback, "reason": "Нет активного ключа n8n"}
    try:
        with client.stream(
            "GET",
            N8N + "/api/v1/executions",
            params={"limit": 12, "includeData": "false"},
            headers={"X-N8N-API-KEY": secret(conn, row["secret_ref"]).decode()},
        ) as response:
            response.raise_for_status()
            buf = bytearray()
            for chunk in response.iter_bytes():
                buf.extend(chunk)
                if len(buf) > 256_000:
                    raise ValueError("size")
        import json

        clean = []
        for item in json.loads(buf)["data"][:12]:
            eid, wid, state = str(item["id"]), str(item["workflowId"]), item["status"]
            if not re.fullmatch(r"[0-9]{1,22}", eid) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", wid):
                continue
            clean.append(
                {
                    "id": eid,
                    "source": wid,
                    "state": state
                    if state in ("success", "error", "crashed", "canceled", "running", "waiting", "new")
                    else "unknown",
                    "created_at": datetime.fromisoformat(item["startedAt"])
                    if item.get("startedAt")
                    else None,
                    "url": f"http://127.0.0.1:5678/workflow/{wid}/executions/{eid}",
                }
            )
        return {"mode": "n8n", "items": clean}
    except (ValueError, TypeError, httpx.HTTPError, KeyError, AttributeError):
        return {**fallback, "reason": "n8n не ответил или доступ ограничен"}


def probe(conn: Connection[dict], key: str) -> str:
    try:
        if key == "n8n":
            return "online" if executions(conn)["mode"] == "n8n" else "fallback"
        if key in TARGETS:
            return "online" if local("ping", key, {}).status_code == 200 else "offline"
        if key == "webhook":
            return "online" if len(secret(conn, "webhook")) >= 32 else "offline"
        if key == "csv":
            return "online" if stock() else "offline"
        if key == "postgres":
            with connect() as readonly:
                readonly.execute("SET TRANSACTION READ ONLY")
                readonly.execute("SELECT count(*) FROM northline.receipt LIMIT 1")
                return (
                    "online"
                    if readonly.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
                    == "on"
                    else "offline"
                )
    except (ValueError, KeyError, OSError, httpx.HTTPError, Invalid):
        return "offline"
    return "offline"

"""FlowBridge v1. No downstream API work on webhook reception."""

import csv
import io
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, FastAPI, Header, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError

from . import auth, engine
from .auth import Admin, Operator, User
from .connectors import executions, probe
from .db import audit, connect
from .reporting import metrics, runs
from .workflow import (
    SOURCE,
    Draft,
    Invalid,
    Scenario,
    Strict,
    preview,
    publish,
    template,
)

app = FastAPI(
    title="FlowBridge",
    version="1.0.0",
    description="Northline • local integration laboratory",
    docs_url="/v1/docs",
    openapi_url="/v1/openapi.json",
    redoc_url=None,
)
routes = APIRouter(prefix="/v1")
routes.include_router(auth.router)
Source = Annotated[str, Path(pattern=SOURCE)]
windows: dict[str, deque] = defaultdict(deque)


@app.exception_handler(Invalid)
async def invalid(_: Request, exc: Invalid):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def malformed(_: Request, exc: RequestValidationError):
    # Never return the value that failed validation (e.g. password).
    return JSONResponse({"detail": "Проверьте типы, обязательные поля и порядок шагов."}, status_code=422)


@app.exception_handler(psycopg.Error)
async def database_error(_: Request, exc: psycopg.Error):
    return JSONResponse({"detail": "Хранилище временно недоступно"}, status_code=503)


@app.middleware("http")
async def guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and not re.fullmatch(r"https?://(localhost|127\.0\.0\.1)(:[0-9]{1,5})?", origin):
        return JSONResponse({"detail": "Только локальная лаборатория"}, status_code=403)
    size = request.headers.get("content-length", "0")
    if not size.isdigit() or len(size) > 6 or int(size) > 32768 or request.headers.get("transfer-encoding"):
        return JSONResponse({"detail": "Лимит 32 КБ"}, status_code=413)
    path = request.url.path
    login = path == "/v1/session" and request.method == "POST"
    bucket, limit = (
        ("login", 30) if login else (("inbox", 12000) if path.startswith("/v1/inbox/") else ("ui", 3000))
    )
    window = windows[bucket]
    now = time.monotonic()
    while window and window[0] < now - 60:
        window.popleft()
    if len(window) >= limit:
        return JSONResponse(
            {"detail": "Слишком много запросов"}, status_code=429, headers={"Retry-After": "60"}
        )
    window.append(now)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


class Envelope(Strict):
    event_id: str = Field(min_length=3, max_length=55)
    payload: dict


class Demo(Strict):
    scenario: Scenario = "ok"
    source: str = Field(default="orders", pattern=SOURCE)


class Replay(Strict):
    repair: bool = False


@routes.get("/health")
def health() -> dict:
    with connect() as conn:
        conn.execute("SELECT id FROM workspace LIMIT 1")
    return {"status": "ok"}


@routes.post(
    "/inbox/{source}",
    status_code=202,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": Envelope.model_json_schema(),
                    "example": {
                        "event_id": "evt-701",
                        "payload": {"order_id": "NL-701", "sku": "SKU-42", "qty": 2},
                    },
                }
            },
        }
    },
)
async def inbox(
    source: Source,
    request: Request,
    x_timestamp: Annotated[str, Header()],
    x_signature: Annotated[str, Header()],
) -> dict:
    """Sign source + '.' + Unix timestamp + '.' + exact bytes, HMAC-SHA256 hex. JSON: {event_id,payload}."""
    from starlette.concurrency import run_in_threadpool

    raw = await request.body()

    def receive():
        with connect() as conn:
            engine.check_signature(conn, source, raw, x_timestamp, x_signature)
            try:
                event = Envelope.model_validate_json(raw)
            except ValidationError:
                raise Invalid("Некорректный формат события") from None
            return engine.accept(conn, source, event.event_id, event.payload)

    return await run_in_threadpool(receive)


@routes.post("/demo", status_code=202)
def generate(actor: Operator, data: Demo) -> dict:
    ref = secrets.token_hex(5)
    with connect() as conn:
        flow = conn.execute(
            "SELECT sample FROM workflow JOIN workflow_version USING(source,version) WHERE source=%s",
            (data.source,),
        ).fetchone()
        if not flow:
            raise Invalid("Сценарий не найден", 404)
        payload = flow["sample"]
        payload["number" if "number" in payload else "order_id"] = "NL-" + ref.upper()
        if data.scenario == "bad":
            payload.pop("qty", None)
            payload.pop("units", None)
        result = engine.accept(conn, data.source, "demo-" + ref, payload, data.scenario)
        audit(conn, actor, "demo." + data.scenario, str(result["correlation_id"]))
        return result


@routes.get("/connections")
def connections(user: User) -> list:
    with connect() as conn:
        return conn.execute("""SELECT id,label,kind,mode,status,last_test,enabled,
            CASE WHEN secret_ref IS NULL THEN NULL ELSE '••••••••' END AS credential
            FROM connection ORDER BY id""").fetchall()


@routes.post("/connections/{key}/test")
def test_connection(key: str, actor: Operator) -> dict:
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM connection WHERE id=%s AND enabled FOR UPDATE", (key,)).fetchone():
            raise Invalid("Нет активного подключения", 409)
        status = probe(conn, key)
        conn.execute("UPDATE connection SET status=%s,last_test=now() WHERE id=%s", (status, key))
        audit(conn, actor, "test." + status, key)
        return {"status": status}


@routes.post("/connections/{key}/{action}")
def toggle(key: str, action: Literal["revoke", "restore"], actor: Admin) -> dict:
    with connect() as conn:
        enabled = action == "restore"
        row = conn.execute(
            "UPDATE connection SET enabled=%s,status=%s WHERE id=%s RETURNING id",
            (enabled, "untested" if enabled else "revoked", key),
        ).fetchone()
        if not row:
            raise Invalid("Подключение не найдено", 404)
        audit(conn, actor, action, key)
        return {"enabled": enabled}


@routes.get("/n8n/executions")
def n8n(user: User) -> dict:
    with connect() as conn:
        return executions(conn)


@routes.get("/workflows")
def scenarios(user: User) -> dict:
    with connect() as conn:
        items = conn.execute("""SELECT v.source,v.version,w.title,v.max_attempts,v.every_minutes,v.created_at,v.sample,
            w.version AS current,CASE WHEN w.version=v.version THEN w.next_tick END AS next_tick,
            (SELECT jsonb_agg(s.definition ORDER BY s.position) FROM step s WHERE (s.source,s.version)=(v.source,v.version)) AS steps
            FROM workflow_version v JOIN workflow w USING(source) ORDER BY v.source DESC,v.version DESC""").fetchall()
        return {"items": items, "template": template().model_dump(exclude_none=True)}


@routes.post("/workflows/{source}/dry-run")
def dry_run(source: Source, data: Draft, actor: Operator) -> dict:
    return preview(data)


@routes.post("/workflows/{source}/publish")
def release(source: Source, data: Draft, actor: Admin) -> dict:
    with connect() as conn:
        return publish(conn, actor, source, data)


QueryState = Annotated[str, Query(pattern=r"^[a-z]{0,16}$")]
QuerySearch = Annotated[str, Query(pattern=r"^[a-zA-Z0-9-]{0,64}$")]


@routes.get("/runs")
def events(
    user: User,
    state: QueryState = "",
    q: QuerySearch = "",
    start: datetime | None = None,
    end: datetime | None = None,
    offset: int = Query(0, ge=0, le=1000000),
    limit: int = Query(50, ge=1, le=100),
) -> dict:
    with connect() as conn:
        return runs(conn, state, q, start, end, offset, limit)


@routes.get("/runs/{run_id}/steps")
def timeline(run_id: UUID, user: User) -> dict:
    with connect() as conn:
        run = conn.execute(
            """SELECT r.*,e.raw_schema,e.scenario,e.raw_encrypted IS NULL AS purged FROM run r JOIN incoming_event e ON r.id=e.id WHERE r.id=%s""",
            (run_id,),
        ).fetchone()
        if not run:
            raise Invalid("Запуск не найден", 404)
        attempts = conn.execute(
            """SELECT s.position,s.definition,a.attempt,a.state,a.code,a.started,a.duration_ms,
            a.snapshot,a.reason,o.status,d.id AS letter_id FROM step s
            LEFT JOIN outbox o ON o.position=s.position AND o.run_id=%s
            LEFT JOIN step_attempt a ON a.outbox_id=o.id
            LEFT JOIN dead_letter d ON d.outbox_id=o.id AND d.closed IS NULL AND a.attempt=o.attempt
            WHERE s.source=%s AND s.version=%s ORDER BY s.position,a.attempt""",
            (run_id, run["source"], run["version"]),
        ).fetchall()
        return {"run": run, "steps": attempts}


@routes.post("/runs/{run_id}/cancel")
def cancel(run_id: UUID, actor: Operator) -> dict:
    with connect() as conn:
        engine.cancel(conn, run_id, actor)
    return {"ok": True}


@routes.delete("/runs/{run_id}/payload")
def erase(run_id: UUID, actor: Admin) -> dict:
    with connect() as conn:
        if not engine.purge(conn, run_id):
            raise Invalid("Данные уже удалены или запуск не завершён", 409)
        audit(conn, actor, "purged", str(run_id))
    return {"ok": True}


@routes.get("/dead-letters/{letter_id}")
def info(letter_id: int, user: User) -> dict:
    with connect() as conn:
        job = engine.letter(conn, letter_id)
        return {**engine.comparison(job), "repairable": job["scenario"] in {"reject", "permanent"}}


@routes.post("/dead-letters/{letter_id}/replay")
def retry(letter_id: int, actor: Operator, data: Replay = Replay()) -> dict:
    with connect() as conn:
        engine.replay(conn, letter_id, actor, data.repair)
    return {"ok": True}


@routes.post("/dead-letters/{letter_id}/reconcile")
def compare(letter_id: int, actor: Operator) -> dict:
    with connect() as conn:
        return {"result": engine.reconcile(conn, letter_id, actor)}


@routes.get("/metrics")
def summary(user: User, days: int = Query(1, ge=1, le=7)) -> dict:
    if days not in (1, 7):
        raise Invalid("Ожидается 1 или 7")
    with connect() as conn:
        return metrics(conn, days)


@routes.get("/audit")
def audit_trail(user: User) -> list:
    with connect() as conn:
        return conn.execute("SELECT * FROM audit_event ORDER BY created_at DESC LIMIT 150").fetchall()


@routes.get("/export.csv")
def export(
    actor: Operator,
    state: QueryState = "",
    q: QuerySearch = "",
    start: datetime | None = None,
    end: datetime | None = None,
) -> Response:
    with connect() as conn:
        data = runs(conn, state, q, start, end, 0, 10000)
        audit(conn, actor, "csv", str(len(data["items"])))
    text = io.StringIO()
    columns = [
        "id",
        "event_id",
        "source",
        "version",
        "state",
        "created_at",
        "duration_ms",
        "attempt",
        "reason",
    ]
    writer = csv.DictWriter(text, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(data["items"])
    return Response(
        text.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="flowbridge.csv"'},
    )


app.include_router(routes)

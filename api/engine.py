"""One durable operation per step. Only the current lease can write its outcome."""

import hmac
import json
import random
import re
import time
from collections.abc import Callable
from uuid import UUID, uuid4

import httpx
from psycopg import Connection
from psycopg.types.json import Jsonb

from .connectors import local, retry_after
from .db import audit, box, canonical, connect, digest, secret
from .workflow import Invalid, Step, mapped, safe_view, schema

ACTIVE = ("queued", "working", "waiting")
TERMINAL = ("succeeded", "filtered", "cancelled")
LEASE_SECONDS = 12


def check_signature(conn: Connection[dict], source: str, body: bytes, stamp: str, sig: str) -> None:
    if (
        not re.fullmatch(r"[0-9]{10}", stamp)
        or abs(time.time() - int(stamp)) > 300
        or not re.fullmatch(r"[a-f0-9]{64}", sig)
    ):
        raise Invalid("Недействительная подпись", 401)
    key = secret(conn, "webhook")
    expected = hmac.digest(key, f"{source}.{stamp}.".encode() + body, "sha256").hex()
    if not hmac.compare_digest(expected, sig):
        raise Invalid("Недействительная подпись", 401)
    if not conn.execute("SELECT id FROM connection WHERE id='webhook' AND enabled").fetchone():
        raise Invalid("Приём отключён", 409)


def enqueue(conn: Connection[dict], run_id: UUID, pos: int, delay: float = 0) -> None:
    opkey = digest(f"{run_id}:{pos}".encode())
    conn.execute(
        """INSERT INTO outbox(run_id,position,operation_key,next_at)
        VALUES (%s,%s,%s,clock_timestamp()+ (%s * interval '1 second'))""",
        (run_id, pos, opkey, delay),
    )


def accept(conn: Connection[dict], source: str, event_id: str, payload: dict, scenario: str = "ok") -> dict:
    if not re.fullmatch(r"(?:evt|nl|tick|demo|load|test)-[a-zA-Z0-9-]{1,48}", event_id):
        raise Invalid("Ожидается идентификатор evt-…")
    flow = conn.execute("SELECT version FROM workflow WHERE source=%s", (source,)).fetchone()
    if not flow:
        raise Invalid("Сценарий не найден", 404)
    try:
        body = canonical(payload)
    except (ValueError, TypeError, RecursionError):
        raise Invalid("Неверный JSON") from None
    checksum = digest(body)
    run_id = uuid4()
    inserted = conn.execute(
        """INSERT INTO incoming_event(id,source,event_id,digest,raw_encrypted,raw_schema,scenario)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(workspace,source,event_id) DO NOTHING RETURNING id""",
        (run_id, source, event_id, checksum, box().encrypt(body), Jsonb(schema(payload)), scenario),
    ).fetchone()
    if not inserted:
        prior = conn.execute(
            "SELECT id,digest FROM incoming_event WHERE workspace='northline' AND source=%s AND event_id=%s",
            (source, event_id),
        ).fetchone()
        if not prior or prior["digest"] != checksum:
            raise Invalid("event_id уже связан с другим содержимым", 409)
        return {"correlation_id": prior["id"], "duplicate": True}
    conn.execute(
        "INSERT INTO run(id,source,version,event_id,state) VALUES (%s,%s,%s,%s,'queued')",
        (run_id, source, flow["version"], event_id),
    )
    enqueue(conn, run_id, 0)
    return {"correlation_id": run_id, "duplicate": False}


def tick() -> int:
    with connect() as conn:
        due = conn.execute("""SELECT w.source,w.next_tick,w.every_minutes,v.sample FROM workflow w JOIN workflow_version v USING(source,version)
            WHERE w.next_tick<=now() ORDER BY w.next_tick LIMIT 10 FOR UPDATE OF w SKIP LOCKED""").fetchall()
        for item in due:
            scheduled = int(item["next_tick"].timestamp())
            sample = item["sample"]
            field = "number" if "number" in sample else "order_id"
            sample[field] = "NL-" + digest(f"{item['source']}-{scheduled}".encode())[:12].upper()
            accept(conn, item["source"], f"tick-{scheduled}", sample)
            conn.execute(
                "UPDATE workflow SET next_tick=now()+every_minutes*interval '1 minute' WHERE source=%s",
                (item["source"],),
            )
        return len(due)


def reserve(limit: int = 24) -> list[int]:
    """Mark before sending a hint. If Redis is unavailable 'sent' expires safely."""
    with connect() as conn:
        rows = conn.execute(
            """WITH candidates AS (
            SELECT id FROM outbox WHERE (status='ready' AND next_at<=clock_timestamp())
              OR (status='sent' AND lease_until<=clock_timestamp())
            ORDER BY next_at,id LIMIT %s FOR UPDATE SKIP LOCKED)
            UPDATE outbox o SET status='sent',lease_until=clock_timestamp()+interval '15 seconds'
               FROM candidates c WHERE o.id=c.id RETURNING o.id""",
            (limit,),
        ).fetchall()
        return [r["id"] for r in rows]


JOB_SQL = """SELECT o.*,r.source,r.version,r.state AS run_state,r.normalized,e.scenario,
        s.definition,v.max_attempts, e.raw_encrypted
        FROM outbox o JOIN run r ON r.id=o.run_id JOIN incoming_event e ON e.id=r.id
        JOIN step s ON (s.source,s.version,s.position)=(r.source,r.version,o.position)
        JOIN workflow_version v ON (v.source,v.version)=(r.source,r.version) """


def claim(job_id: int) -> dict | None:
    with connect() as conn:
        lease = uuid4()
        row = conn.execute(
            """UPDATE outbox SET status='leased',lease=%s,
           lease_until=clock_timestamp()+%s*interval '1 second',attempt=attempt+1,cycle_attempt=cycle_attempt+1
           WHERE id=%s AND status IN ('ready','sent') AND next_at<=clock_timestamp() RETURNING run_id,attempt""",
            (lease, LEASE_SECONDS, job_id),
        ).fetchone()
        if not row:
            return None
        conn.execute("UPDATE run SET state='working',reason=NULL WHERE id=%s", (row["run_id"],))
        conn.execute(
            "INSERT INTO step_attempt(outbox_id,attempt,state) VALUES (%s,%s,'working')",
            (job_id, row["attempt"]),
        )
        return conn.execute(JOB_SQL + "WHERE o.id=%s", (job_id,)).fetchone()


def advance(
    conn: Connection[dict], job: dict, skip: int = 0, wait: float = 0, filtered: bool = False
) -> None:
    next_pos = job["position"] + 1 + skip
    conn.execute("UPDATE outbox SET status='done',lease=NULL,lease_until=NULL WHERE id=%s", (job["id"],))
    if (
        filtered
        or not conn.execute(
            "SELECT 1 FROM step WHERE source=%s AND version=%s AND position=%s",
            (job["source"], job["version"], next_pos),
        ).fetchone()
    ):
        conn.execute(
            "UPDATE run SET state=%s,reason=NULL,finished=clock_timestamp() WHERE id=%s",
            ("filtered" if filtered else "succeeded", job["run_id"]),
        )
    else:
        conn.execute(
            "UPDATE run SET state=%s,reason=NULL,position=%s WHERE id=%s",
            ("waiting" if wait else "queued", next_pos, job["run_id"]),
        )
        enqueue(conn, job["run_id"], next_pos, wait)


def outcome(
    conn: Connection[dict],
    job: dict,
    state: str,
    reason: str | None = None,
    code: int | None = None,
    wait: float = 0,
    skip: int = 0,
    normalized: dict | None = None,
) -> None:
    if not conn.execute(
        "SELECT id FROM outbox WHERE id=%s AND status='leased' AND lease=%s FOR UPDATE",
        (job["id"], job["lease"]),
    ).fetchone():
        return  # stale worker fenced by a newer lease or a completed reconciliation
    if state == "retry" and job["cycle_attempt"] >= job["max_attempts"]:
        state, reason = "dead", f"Лимит попыток · {reason}"
    if normalized is not None:
        conn.execute(
            "UPDATE run SET normalized=%s,normalized_schema=%s WHERE id=%s",
            (Jsonb(normalized), Jsonb(schema(normalized)), job["run_id"]),
        )
    snapshot = normalized or job["normalized"] or {}
    conn.execute(
        """UPDATE step_attempt SET state=%s,code=%s,reason=%s,
        duration_ms=greatest(0,round(extract(epoch FROM clock_timestamp()-started)*1000))::int,snapshot=%s
        WHERE outbox_id=%s AND attempt=%s""",
        (state, code, reason, Jsonb(snapshot), job["id"], job["attempt"]),
    )
    if state in ("ok", "filtered", "skip"):
        advance(conn, job, skip, wait, state == "filtered")
    elif state == "retry":
        delay = max(wait, min(2 ** (job["cycle_attempt"] - 1), 60) + random.uniform(0.03, 0.25))
        conn.execute(
            """UPDATE outbox SET status='ready',lease=NULL,lease_until=NULL,next_at=clock_timestamp()+%s*interval '1 second' WHERE id=%s""",
            (delay, job["id"]),
        )
        conn.execute("UPDATE run SET state='waiting',reason=%s WHERE id=%s", (reason, job["run_id"]))
    else:
        conn.execute("UPDATE outbox SET status='dead',lease=NULL,lease_until=NULL WHERE id=%s", (job["id"],))
        conn.execute(
            "INSERT INTO dead_letter(outbox_id,reason,review) VALUES (%s,%s,%s)",
            (job["id"], reason, state == "review"),
        )
        conn.execute(
            "UPDATE run SET state=%s,reason=%s,finished=clock_timestamp() WHERE id=%s",
            (state, reason, job["run_id"]),
        )
        audit(conn, "worker", state, str(job["run_id"]))
        failed = conn.execute(
            "SELECT state FROM run WHERE finished IS NOT NULL ORDER BY finished DESC LIMIT 3"
        ).fetchall()
        if len(failed) == 3 and all(f["state"] in {"review", "dead"} for f in failed):
            audit(conn, "worker", "alert:3", job["source"])


def confirmed_write(response: httpx.Response, job: dict, target: str) -> bool:
    """Only our local recipients' final receipt can advance the workflow.

    This is not a generic HTTP rule. A provider with an asynchronous contract
    needs a lookup, a status callback or another explicit confirmation.
    """
    if response.status_code not in (200, 201):
        return False
    try:
        receipt = response.json()
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(receipt, dict)
        and receipt.get("stored") is True
        and receipt.get("fingerprint") == digest(canonical(job["normalized"]))
        and "operation_key" in receipt
        and receipt["operation_key"] == (None if target == "legacy" else job["operation_key"])
    )


def execute(job_id: int, after_send: Callable[[], None] | None = None) -> None:
    job = claim(job_id)
    if not job:
        return
    step = Step.model_validate(job["definition"])
    params: dict = {"state": "ok"}
    try:
        if step.kind == "map":
            if not job["raw_encrypted"]:
                raise Invalid("Истёк срок хранения данных")
            params["normalized"] = mapped(step, json.loads(box().decrypt(job["raw_encrypted"])))
        elif step.kind in ("filter", "condition"):
            if job["normalized"]["qty"] < (step.threshold or 1):
                params = (
                    {"state": "filtered"}
                    if step.kind == "filter"
                    else {"state": "skip", "skip": 1, "reason": "Следующий шаг пропущен"}
                )
        elif step.kind == "delay":
            params["wait"] = step.seconds
        else:
            response = local(
                "deliver",
                step.target or "",
                {
                    "scenario": job["scenario"],
                    "key": job["operation_key"],
                    "attempt": job["attempt"],
                    "payload": job["normalized"],
                },
            )
            if after_send:
                after_send()
            code = response.status_code
            if code == 429 or code >= 500:
                params = {
                    "state": "review" if step.target == "legacy" and code >= 500 else "retry",
                    "reason": f"HTTP {code}",
                    "wait": retry_after(response.headers.get("Retry-After")),
                }
            elif not 200 <= code < 300:
                params = {"state": "dead", "reason": f"HTTP {code} · запрос отклонён"}
            elif not confirmed_write(response, job, step.target or ""):
                params = {
                    "state": "review",
                    "reason": f"HTTP {code} · нет подтверждения записи, нужна сверка",
                }
            params["code"] = code
    except Invalid as e:
        params = {"state": "dead", "reason": e.detail}
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        params = {"state": "retry", "reason": "Соединение не установлено"}
    except httpx.TimeoutException:
        params = {"state": "review" if step.target == "legacy" else "retry", "reason": "Таймаут ответа"}
    except httpx.HTTPError:
        params = {"state": "review", "reason": "Ответ потерян · результат неизвестен"}
    with connect() as conn:
        outcome(conn, job, **params)


def recover() -> int:
    with connect() as conn:
        rows = conn.execute(
            JOB_SQL
            + """ WHERE o.status='leased' AND o.lease_until<=clock_timestamp()
              ORDER BY o.id LIMIT 32 FOR UPDATE OF o SKIP LOCKED"""
        ).fetchall()
        for job in rows:
            if job["definition"]["kind"] in {"http", "notify"}:
                outcome(conn, job, "review", "Истёк lease после отправки · нужна сверка")
            else:
                outcome(conn, job, "retry", "Воркер прерван")
        return len(rows)


def cancel(conn: Connection[dict], run_id: UUID, actor: str) -> None:
    row = conn.execute(
        "UPDATE outbox SET status='cancelled' WHERE run_id=%s AND status IN ('sent','ready') RETURNING id",
        (run_id,),
    ).fetchone()
    if not row:
        raise Invalid("Прервать можно только до начала шага", 409)
    conn.execute(
        "UPDATE run SET state='cancelled',reason=NULL,finished=clock_timestamp() WHERE id=%s", (run_id,)
    )
    audit(conn, actor, "cancelled", str(run_id))


def letter(conn: Connection[dict], letter_id: int, lock: bool = False) -> dict:
    row = conn.execute(
        JOB_SQL
        + """ JOIN dead_letter d ON d.outbox_id=o.id
        WHERE d.id=%s AND d.closed IS NULL AND o.status='dead' """
        + ("FOR UPDATE OF d,o" if lock else ""),
        (letter_id,),
    ).fetchone()
    if not row:
        raise Invalid("Запись уже обработана или не найдена", 404)
    return row


def comparison(job: dict) -> dict:
    raw = safe_view(json.loads(box().decrypt(job["raw_encrypted"]))) if job["raw_encrypted"] else None
    return {
        "before": raw,
        "after": job["normalized"],
        "step": job["definition"],
        "position": job["position"],
        "review": job["run_state"] == "review",
        "can_replay": job["run_state"] == "dead" and raw is not None,
        "run_id": job["run_id"],
        "attempts": job["attempt"],
        "version": job["version"],
    }


def replay(conn: Connection[dict], letter_id: int, actor: str, repair: bool = False) -> None:
    job = letter(conn, letter_id, True)
    if not comparison(job)["can_replay"]:
        raise Invalid("Требуется сверка или истёк срок хранения", 409)
    if repair:
        if job["scenario"] not in {"reject", "permanent"}:
            raise Invalid("Исправление доступно только для тестовых отказов", 409)
        conn.execute("UPDATE incoming_event SET scenario='ok' WHERE id=%s", (job["run_id"],))
        audit(conn, actor, "simulator.repaired", str(job["run_id"]))
    conn.execute("UPDATE dead_letter SET closed=now(),outcome='replay' WHERE id=%s", (letter_id,))
    conn.execute(
        "UPDATE outbox SET status='ready',cycle_attempt=0,next_at=clock_timestamp() WHERE id=%s", (job["id"],)
    )
    conn.execute("UPDATE run SET state='queued',reason=NULL,finished=NULL WHERE id=%s", (job["run_id"],))
    audit(conn, actor, "replay", str(job["run_id"]))


def reconcile(conn: Connection[dict], letter_id: int, actor: str) -> str:
    job = letter(conn, letter_id, True)
    if job["run_state"] != "review" or not job["normalized"]:
        raise Invalid("Сверка недоступна", 409)
    try:
        target = job["definition"]["target"]
        response = local("lookup", target, {"payload": job["normalized"], "key": job["operation_key"]})
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("lookup not final")
        info = response.json()
        # A partial or malformed lookup must never be treated as proof of absence.
        if (
            not isinstance(info, dict)
            or type(info.get("count")) is not int
            or info["count"] not in (0, 1, 2)
            or type(info.get("matches")) is not bool
            or (target != "legacy" and type(info.get("same_operation")) is not bool)
            or (info["count"] != 1 and (info["matches"] or info.get("same_operation")))
        ):
            raise ValueError("invalid lookup result")
    except (ValueError, RecursionError, httpx.HTTPError):
        raise Invalid("Сверка недоступна, повтор заблокирован", 503) from None
    protected = target != "legacy"
    if protected and info["count"] == 1 and info["matches"] and info["same_operation"]:
        result = "confirmed"
        conn.execute(
            "UPDATE dead_letter SET closed=clock_timestamp(),outcome='confirmed' WHERE id=%s", (letter_id,)
        )
        conn.execute(
            "UPDATE step_attempt SET state='confirmed',reason='Подтверждено сверкой' WHERE outbox_id=%s AND attempt=%s",
            (job["id"], job["attempt"]),
        )
        advance(conn, job)
    elif info["count"] == 0 and protected:
        # Replay only where the provider also guarantees stable idempotency keys.
        result = "missing"
        conn.execute(
            "UPDATE dead_letter SET review=false,reason='Не найдено · разрешён повтор с тем же ключом' WHERE id=%s",
            (letter_id,),
        )
        conn.execute("UPDATE run SET state='dead',reason='Операция не найдена' WHERE id=%s", (job["run_id"],))
    else:
        result = "manual"
        detail = "Нет однозначного подтверждения. Требуется ручная проверка."
        if not protected:
            detail = "Архив не подтверждает ключ операции. Нужна ручная проверка реестра."
        elif info["count"] == 1 and info["matches"] and not info["same_operation"]:
            detail = "Номер и данные совпали, но ключ операции другой. Повтор заблокирован."
        conn.execute("UPDATE run SET reason=%s WHERE id=%s", (detail, job["run_id"]))
        conn.execute("UPDATE dead_letter SET reason=%s WHERE id=%s", (detail, letter_id))
    audit(conn, actor, "reconcile." + result, str(job["run_id"]))
    return result


def purge(conn: Connection[dict], run_id: UUID | None = None) -> int:
    condition = "AND e.id=%s" if run_id else "AND e.received < now()-interval '7 days'"
    args = (run_id,) if run_id else ()
    ids = [
        row["id"]
        for row in conn.execute(
            """UPDATE incoming_event e SET raw_encrypted=NULL FROM run r
        WHERE e.id=r.id AND r.state NOT IN ('working','waiting','queued') AND e.raw_encrypted IS NOT NULL """
            + condition
            + " RETURNING e.id",
            args,
        )
    ]
    if ids:
        conn.execute("UPDATE run SET normalized=NULL WHERE id=ANY(%s)", (ids,))
        conn.execute(
            "UPDATE step_attempt a SET snapshot=NULL FROM outbox o WHERE a.outbox_id=o.id AND o.run_id=ANY(%s)",
            (ids,),
        )
    return len(ids)

"""The demo is deliberately single-tenant and loopback-only."""

import hashlib
import json
import os
import secrets
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from psycopg import Connection
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DOCKER = os.getenv("FB_DOCKER") == "1"
DATA = Path("/data") if DOCKER else Path(".local/data")
DATABASE = os.getenv("FB_DATABASE", "flowbridge_demo")
if DATABASE not in {"flowbridge_test", "flowbridge_demo", "flowbridge_load"}:
    raise RuntimeError("Not an isolated demo database")
MOCK = "http://simulator:8182" if DOCKER else "http://127.0.0.1:8182"
N8N = "http://n8n:5678" if DOCKER else "http://127.0.0.1:5678"
BROKER = "redis://redis:6379/0" if DOCKER else "redis://127.0.0.1:63791/0"
ROLES = ["admin", "operator", "viewer"]
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=32768, parallelism=2)
CONNECTIONS = [
    ("webhook", "Northline • Заказы", "Webhook · HMAC", "Local real", "webhook"),
    ("warehouse", "Склад", "HTTP REST", "Simulator", "service"),
    ("crm", "Northline CRM", "HTTP REST", "Simulator", "service"),
    ("legacy", "Архив заказов", "HTTP REST", "Simulator", "service"),
    ("notify", "Уведомления", "HTTP REST", "Simulator", "service"),
    ("postgres", "Реестр доставок", "PostgreSQL · read only", "Local real", None),
    ("csv", "Остатки SKU", "CSV · UTF-8", "Local real", None),
    ("n8n", "n8n", "Public API v1", "Adapter unverified", None),
]


def provision() -> None:
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, value in [
        ("db_password", secrets.token_hex(32)),
        ("master.key", Fernet.generate_key().decode()),
        ("webhook.key", secrets.token_hex(32)),
    ]:
        path = DATA / name
        if not path.exists():
            with path.open("x") as fp:
                path.chmod(0o600)
                fp.write(value + "\n")
        if DOCKER:
            os.chown(path, 10001, 10001)
    if DOCKER:
        os.chown(DATA, 10001, 10001)
        DATA.chmod(0o700)
        # PostgreSQL mounts only this volume; it never needs HMAC or encryption keys.
        pw = Path("/db-login/password")
        pw.write_bytes((DATA / "db_password").read_bytes())
        pw.chmod(0o444)


@lru_cache(maxsize=1)
def box() -> Fernet:
    return Fernet((DATA / "master.key").read_bytes().strip())


def conninfo() -> str:
    return make_conninfo(
        host="postgres" if DOCKER else "127.0.0.1",
        port=5432 if DOCKER else 54161,
        dbname=DATABASE,
        user="flowbridge",
        password=(DATA / "db_password").read_text().strip(),
        connect_timeout=3,
        options="-c timezone=UTC -c statement_timeout=8000 -c lock_timeout=3000",
    )


@lru_cache(maxsize=1)
def pool() -> ConnectionPool:
    return ConnectionPool(
        conninfo(),
        min_size=1,
        max_size=16,
        timeout=6,
        kwargs={"row_factory": dict_row},
        open=True,
        check=ConnectionPool.check_connection,
    )


def connect():
    return pool().connection()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj: object) -> bytes:
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def secret(conn: Connection[dict], name: str) -> bytes:
    row = conn.execute("SELECT ciphertext FROM encrypted_secret_ref WHERE id=%s", (name,)).fetchone()
    if not row:
        raise ValueError("No key")
    return box().decrypt(row["ciphertext"])


def audit(conn: Connection[dict], actor: str, action: str, subject: str) -> None:
    conn.execute("INSERT INTO audit_event(actor,action,subject) VALUES (%s,%s,%s)", (actor, action, subject))


def migrate() -> None:
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(1378211)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS migration(id text PRIMARY KEY, applied timestamptz DEFAULT now())"
        )
        for script in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            if not db.execute("SELECT 1 FROM migration WHERE id=%s", (script.stem,)).fetchone():
                db.execute(script.read_text(), prepare=False)
                db.execute("INSERT INTO migration(id) VALUES (%s)", (script.stem,))
        for role in ROLES:
            if not db.execute("SELECT 1 FROM member WHERE role=%s", (role,)).fetchone():
                db.execute(
                    "INSERT INTO member(role,hash) VALUES (%s,%s)", (role, PASSWORDS.hash(role + "-local"))
                )
        for name, val in [
            ("webhook", (DATA / "webhook.key").read_bytes().strip()),
            ("service", secrets.token_bytes(32)),
        ]:
            db.execute(
                "INSERT INTO encrypted_secret_ref VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (name, box().encrypt(val)),
            )
        for spec in CONNECTIONS:
            db.execute(
                "INSERT INTO connection(id,label,kind,mode,secret_ref) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                spec,
            )
        path = DATA / "n8n_api_key"
        if path.exists() and path.stat().st_size < 4096 and path.read_bytes().strip():
            db.execute(
                "INSERT INTO encrypted_secret_ref VALUES ('n8n',%s) ON CONFLICT(id) DO UPDATE SET ciphertext=excluded.ciphertext",
                (box().encrypt(path.read_bytes().strip()),),
            )
            db.execute("UPDATE connection SET secret_ref='n8n' WHERE id='n8n'")
        else:
            db.execute("UPDATE connection SET secret_ref=NULL WHERE id='n8n'")
            db.execute("DELETE FROM encrypted_secret_ref WHERE id='n8n'")

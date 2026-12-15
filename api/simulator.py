"""Northline HTTP service: independent write transaction; no outbound network."""

import csv
import hmac
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .db import DOCKER, canonical, connect, digest, secret

TARGETS = {"warehouse", "crm", "legacy", "notify"}


def stock() -> dict[str, int]:
    with Path(__file__).with_name("stock.csv").open(encoding="utf8") as raw:
        return {r["sku"]: int(r["available"]) for r in csv.DictReader(raw)}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        # Do not log payloads, URIs, auth or business keys.
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(4)

    def reply(self, status: int, value: dict | None = None):
        body = canonical(value or {})
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if status == 429:
                self.send_header("Retry-After", "1")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self):
        self.reply(200 if self.path == "/health" else 404)

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or not 0 < int(length) <= 4096:
            self.close_connection = True
            return self.reply(413)
        raw = self.rfile.read(int(length))
        with connect() as conn:
            key = secret(conn, "service")
        if not hmac.compare_digest(
            hmac.digest(key, self.path.encode() + raw, "sha256").hex(),
            self.headers.get("X-Local-Signature", ""),
        ):
            return self.reply(401)
        data = json.loads(raw)
        operation, _, target = self.path.lstrip("/").partition("/")
        if target not in TARGETS:
            return self.reply(404)
        if operation == "ping":
            return self.reply(200, {"target": target})
        if operation not in {"deliver", "lookup"}:
            return self.reply(404)
        order = data["payload"]
        ref, checksum = order["order_id"], digest(canonical(order))
        if operation == "lookup":
            with connect() as conn:
                choices = conn.execute(
                    "SELECT fingerprint,operation_key FROM northline.receipt WHERE target=%s AND business_key=%s LIMIT 2",
                    (target, ref),
                ).fetchall()
            return self.reply(
                200,
                {
                    "count": len(choices),
                    "matches": len(choices) == 1 and choices[0]["fingerprint"] == checksum,
                    "same_operation": target != "legacy"
                    and len(choices) == 1
                    and choices[0]["operation_key"] == data["key"],
                },
            )
        case = data["scenario"]
        if target == "warehouse":
            if case == "recover" and data["attempt"] == 1:
                return self.reply(500)
            if case == "rate" and data["attempt"] == 1:
                return self.reply(429)
            if case == "permanent":
                return self.reply(503)
            if order["qty"] > stock().get(order["sku"], 0):
                return self.reply(409)
        if target == "crm" and case == "reject":
            return self.reply(422)
        op = None if target == "legacy" else data["key"]
        if target == "crm" and case == "ambiguous":
            # Simulate another integration storing the same order. No receipt belongs
            # to this operation, and the connection closes before an acknowledgement.
            op = digest(("other-origin:" + data["key"]).encode())
        with connect() as conn:
            saved = conn.execute(
                "INSERT INTO northline.receipt(target,operation_key,business_key,fingerprint) VALUES (%s,%s,%s,%s) ON CONFLICT(operation_key) DO NOTHING RETURNING id",
                (target, op, ref, checksum),
            ).fetchone()
            if saved is None:
                prior = conn.execute(
                    "SELECT fingerprint FROM northline.receipt WHERE operation_key=%s", (op,)
                ).fetchone()
                if prior["fingerprint"] != checksum:
                    return self.reply(409)
        # Fault injection always happens *after* durable commit.
        if target in ("crm", "legacy") and saved:
            if case in {"disconnect", "ambiguous"}:
                self.close_connection = True
                return
            if case == "slow":
                time.sleep(2.5)
        if target == "crm" and case == "pending":
            # 202 confirms intake, not the outcome. Here the CRM has in fact
            # committed, but only a separate lookup can prove that to the caller.
            return self.reply(202, {"accepted": True})
        self.reply(
            201 if saved else 200,
            {"stored": True, "fingerprint": checksum, "operation_key": op},
        )


class Server(ThreadingHTTPServer):
    request_queue_size = 64


if __name__ == "__main__":
    Server(("0.0.0.0" if DOCKER else "127.0.0.1", 8182), Handler).serve_forever()

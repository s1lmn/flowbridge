"""Send only to this application's own loopback API; do not echo the signing key."""

import argparse
import hmac
import time

import httpx

from api.db import DATA, canonical
from api.workflow import SAMPLE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--number", type=int, default=701)
    parser.add_argument("--repeats", type=int, default=0)
    args = parser.parse_args()
    if not (0 <= args.repeats <= 100 and 1 <= args.number <= 999999999):
        parser.error("number 1..999999999, repeats 0..100")
    event = f"evt-{args.number}"
    body = canonical({"event_id": event, "payload": {**SAMPLE, "order_id": f"NL-{args.number}"}})
    key = (DATA / "webhook.key").read_bytes().strip()
    count = 0
    with httpx.Client(base_url="http://127.0.0.1:8181", trust_env=False, timeout=8) as client:
        for _ in range(args.repeats + 1):
            stamp = str(int(time.time()))
            sig = hmac.digest(key, f"orders.{stamp}.".encode() + body, "sha256").hex()
            reply = client.post(
                "/v1/inbox/orders",
                content=body,
                headers={"Content-Type": "application/json", "X-Timestamp": stamp, "X-Signature": sig},
            )
            reply.raise_for_status()
            data = reply.json()
            count += int(data["duplicate"])
    print(event, data["correlation_id"], "duplicates:", count)


if __name__ == "__main__":
    main()

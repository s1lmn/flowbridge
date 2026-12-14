"""Postgres owns delivery. A Celery message contains an integer outbox hint only."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from celery import Celery
from kombu.exceptions import OperationalError

from . import engine
from .db import BROKER, connect

app = Celery("flowbridge", broker=BROKER)
app.conf.update(
    task_acks_late=True,
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    task_publish_retry=False,
    broker_connection_timeout=1,
    broker_transport_options={"socket_connect_timeout": 1, "socket_timeout": 1, "max_retries": 0},
)


@app.task(name="process", ignore_result=True, time_limit=10, soft_time_limit=8)
def process(job: int) -> None:
    try:
        engine.execute(job)
    except Exception:
        # A stale lease will be recovered, without logging database parameters.
        logging.error("Delivery interrupted; lease recovery enabled for outbox %d", job)


def dispatch() -> None:
    last_tick = last_cleanup = 0.0
    fallback = ThreadPoolExecutor(max_workers=2)
    while True:
        try:
            now = time.monotonic()
            if now - last_tick > 1:
                engine.recover()
                engine.tick()
                last_tick = now
            if now - last_cleanup > 60:
                with connect() as conn:
                    engine.purge(conn)
                    conn.execute("DELETE FROM web_session WHERE expires<now()")
                last_cleanup = now
            jobs = engine.reserve(12)
            if not jobs:
                time.sleep(0.15)
                continue
            lost = False
            backfill = []
            for job in jobs:
                if not lost:
                    try:
                        process.apply_async(args=[job], retry=False)
                        continue
                    except (OperationalError, OSError, ConnectionError):
                        lost = True
                backfill.append(fallback.submit(process.run, job))
            for future in backfill:
                future.result()
        except Exception:
            logging.error("Dispatcher cycle interrupted; reserved rows expire automatically")
            time.sleep(1)


if __name__ == "__main__":
    dispatch()

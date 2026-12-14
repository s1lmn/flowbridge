"""Integration tests only run in a disposable, explicitly named database."""

import os
import threading

import pytest

if os.environ.get("FB_DATABASE") != "flowbridge_test":
    raise RuntimeError("Use FB_DATABASE=flowbridge_test; refusing to touch the interactive demo.")

from api.bootstrap import init
from api.db import connect, provision
from api.simulator import Handler, Server


@pytest.fixture(scope="session", autouse=True)
def simulator():
    provision()
    init()
    server = Server(("127.0.0.1", 8182), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield
    server.shutdown()
    server.server_close()
    thread.join(3)


@pytest.fixture(autouse=True)
def fresh():
    with connect() as conn:
        assert conn.execute("SELECT current_database() AS db").fetchone()["db"] == "flowbridge_test"
        conn.execute(
            "TRUNCATE incoming_event,workflow,audit_event,northline.receipt,web_session RESTART IDENTITY CASCADE"
        )
        conn.execute("UPDATE connection SET enabled=true,status='untested'")
    init()

"""Local Linux x86_64 launcher. No Docker daemon or system database required."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import sysconfig
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import psycopg
from psycopg import sql


def wait_for(url: str) -> None:
    opener = build_opener(ProxyHandler({}))
    for _ in range(150):
        try:
            with opener.open(url, timeout=1) as res:
                if res.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.2)
    raise SystemExit("Not ready: " + url)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if mode not in {"demo", "reset", "test", "load", "record", "smoke"}:
        raise SystemExit("Unknown demo mode")
    if mode == "reset" and sys.argv[2:] != ["--confirm", "Northline"]:
        raise SystemExit("Pass reset --confirm Northline to reset the local demo only.")
    if os.getuid() == 0:
        raise SystemExit("Run the Linux fallback as a regular user, not root.")
    os.environ["FB_DOCKER"] = "0"
    os.environ["FB_DATABASE"] = {"load": "flowbridge_load", "test": "flowbridge_test"}.get(
        mode, "flowbridge_demo"
    )
    from api.db import DATA, DATABASE, provision

    provision()
    for port in (54161, 63791, 8181, 8182, 3181):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                raise SystemExit(f"Port {port} is busy; stop the local demo first.") from None
    packages = Path(sysconfig.get_paths()["purelib"])
    pg = packages / "pgserver" / "pginstall" / "bin"
    redis = packages / "redislite" / "bin" / "redis-server"
    python = sys.executable

    def module(name, *args):
        subprocess.run([python, "-m", name, *args], check=True)

    def shutdown(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with ExitStack() as stack:
        root = (
            Path(".local/native")
            if mode in ("demo", "reset")
            else Path(stack.enter_context(tempfile.TemporaryDirectory(dir=".local")))
        )
        root.mkdir(exist_ok=True)
        data = root / "pg16"
        if not (data / "PG_VERSION").is_file():
            subprocess.run(
                [
                    pg / "initdb",
                    "-D",
                    data,
                    "-U",
                    "flowbridge",
                    "--no-locale",
                    "-E",
                    "UTF8",
                    "--auth=scram-sha-256",
                    f"--pwfile={DATA}/db_password",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        subprocess.run(
            [
                pg / "pg_ctl",
                "-D",
                data,
                "-l",
                str((root / "postgres.log").resolve()),
                "-o",
                "-k '' -h 127.0.0.1 -p 54161",
                "-w",
                "start",
            ],
            check=True,
        )
        stack.callback(subprocess.run, [pg / "pg_ctl", "-D", data, "-m", "fast", "-w", "stop"], check=False)
        with psycopg.connect(
            dbname="postgres",
            host="127.0.0.1",
            port=54161,
            user="flowbridge",
            password=(DATA / "db_password").read_text().strip(),
            autocommit=True,
        ) as db:
            if not db.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DATABASE,)).fetchone():
                db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE)))
        if mode == "test":
            module("pytest", "-q")
            return
        module("api.bootstrap", "init")
        if mode == "reset":
            module("api.reset", "--confirm", "Northline")
            return
        children = []

        def spawn(name, cmd, **env):
            log = stack.enter_context((Path(".local") / (name + ".log")).open("wb"))
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **env})
            stack.callback(shutdown, proc)
            children.append((name, proc))

        spawn("redis", [redis, "--bind", "127.0.0.1", "--port", "63791", "--save", "", "--appendonly", "no"])
        spawn("northline", [python, "-m", "api.simulator"])
        wait_for("http://127.0.0.1:8182/health")
        if mode != "load":
            module("api.bootstrap", "seed")
        spawn(
            "api",
            [
                python,
                "-m",
                "uvicorn",
                "api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8181",
                "--no-access-log",
            ],
        )
        spawn(
            "celery",
            [
                python,
                "-m",
                "celery",
                "-A",
                "api.worker:app",
                "worker",
                "--pool=threads",
                "-c",
                "6",
                "--loglevel=WARNING",
                "--without-gossip",
                "--without-mingle",
            ],
        )
        spawn("dispatcher", [python, "-m", "api.worker"])
        wait_for("http://127.0.0.1:8181/v1/health")
        if mode == "load":
            module("scripts.load")
            return
        dist = Path("web/.next")
        shutil.copytree(dist / "static", dist / "standalone/.next/static", dirs_exist_ok=True)
        spawn("next", ["node", "web/.next/standalone/server.js"], HOSTNAME="127.0.0.1", PORT="3181")
        wait_for("http://127.0.0.1:3181/v1/health")
        if mode in ("smoke", "record"):
            module("scripts.e2e" if mode == "smoke" else "scripts.record")
            return
        print("FlowBridge · http://127.0.0.1:3181 · Ctrl+C to stop", flush=True)
        while True:
            for name, proc in children:
                if proc.poll() is not None:
                    raise SystemExit(f"{name} stopped. See .local/{name}.log")
            time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

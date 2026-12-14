"""Reset only the explicitly marked Northline demo, without dropping a database."""

import argparse

from .bootstrap import init
from .db import DATABASE, connect


def reset():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", choices=["Northline"], required=True)
    parser.parse_args()
    if DATABASE != "flowbridge_demo":
        raise SystemExit("Only flowbridge_demo can be reset")
    with connect() as db:
        marker = db.execute(
            "SELECT id FROM workspace WHERE id='northline' AND demo AND current_database()='flowbridge_demo'"
        ).fetchone()
        if not marker:
            raise SystemExit("Missing Northline demo marker")
        db.execute(
            "TRUNCATE incoming_event,workflow,audit_event,northline.receipt,web_session RESTART IDENTITY CASCADE"
        )
        db.execute("UPDATE connection SET enabled=true,status='untested',last_test=NULL")
        db.execute("UPDATE member SET timezone='Europe/Moscow'")
    init()
    print("Northline cleared. Run the seed stage with the simulator online.")


if __name__ == "__main__":
    reset()

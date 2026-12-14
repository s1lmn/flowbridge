"""Interactive local-only key setup for n8n's read-only execution list."""

import getpass
import os
import sys

from api.db import DATA, DOCKER


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Use a local interactive terminal")
    value = getpass.getpass("Local n8n key with execution:list scope only (blank to unlink): ").strip()
    if len(value) > 4095 or (value and (not value.isascii() or not value.isprintable())):
        raise SystemExit("Unexpected key format")
    path = DATA / "n8n_api_key"
    if not value:
        path.unlink(missing_ok=True)
    else:
        tmp = DATA / "n8n_api_key.tmp"
        with tmp.open("x") as fp:
            tmp.chmod(0o600)
            fp.write(value)
        if DOCKER:
            os.chown(tmp, 10001, 10001)
        tmp.replace(path)
    print("Local file updated; run the init migration to refresh the encrypted reference.")


if __name__ == "__main__":
    main()

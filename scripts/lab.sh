#!/usr/bin/env bash
# Native Linux x86_64 fallback; Compose is platform-independent.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p .local
mode="${1:-demo}"
[[ "$mode" =~ ^(demo|smoke|test|load|record|reset)$ ]] || { echo "Usage: ./scripts/lab.sh [demo|smoke|test|load|record|reset --confirm Northline]"; exit 1; }
if [[ ! -x .venv/bin/python ]]; then python3.12 -m venv .venv; fi
source .venv/bin/activate
if [[ ! -f .venv/.flowbridge || requirements-dev.txt -nt .venv/.flowbridge || requirements.txt -nt .venv/.flowbridge ]]; then
  python -m pip install --disable-pip-version-check -r requirements-dev.txt
  python -m pip check
  touch .venv/.flowbridge
fi
export NEXT_TELEMETRY_DISABLED=1
export npm_config_cache="$PWD/.local/npm-cache"
if [[ "$mode" =~ ^(demo|smoke|record)$ ]]; then
  if [[ ! -f web/node_modules/.package-lock.json || web/package-lock.json -nt web/node_modules/.package-lock.json ]]; then
    (cd web && npm ci --no-audit --no-fund)
  fi
  if [[ ! -f web/.next/standalone/server.js || -n "$(find web/app web/package-lock.json web/next.config.mjs -newer web/.next/standalone/server.js -print -quit)" ]]; then
    (cd web && npm run build)
  fi
fi
if [[ "$mode" =~ ^(smoke|record)$ && -z "${FB_BROWSER_PATH:-}" ]]; then python -m playwright install --only-shell chromium; fi
exec python -m scripts.lab "$@"

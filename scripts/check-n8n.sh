#!/bin/sh
# Only in a dedicated local n8n instance. Never print raw execution state.
set -eu
N8N_BIN=${N8N_BIN:-n8n}
INPUT=${INPUT:-n8n}
export N8N_DIAGNOSTICS_ENABLED=false N8N_VERSION_NOTIFICATIONS_ENABLED=false N8N_TEMPLATES_ENABLED=false N8N_PERSONALIZATION_ENABLED=false
"$N8N_BIN" --version
"$N8N_BIN" import:workflow --separate --input="$INPUT/"
for id in FBNormalize001 FBStockCheck02 FBReceipt00003; do
  case "$id" in
    FBNormalize001) result='"order_id": "NL-701"' ;;
    FBStockCheck02) result='"remaining": 6' ;;
    FBReceipt00003) result='"total_rub": 6980' ;;
  esac
  output=$("$N8N_BIN" execute --id="$id" --rawOutput)
  printf '%s\n' "$output" | grep -qF '"status": "success"'
  printf '%s\n' "$output" | grep -qF "$result"
  printf '%s PASS: %s\n' "$id" "$result"
done

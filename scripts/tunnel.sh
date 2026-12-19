#!/usr/bin/env bash
# Serve TruePayee's MCP server at the fixed ngrok URL, for the Claude custom connector. Ctrl-C stops both.
#
#   scripts/tunnel.sh
#
# Uses the "truepayee" endpoint in ~/Library/Application Support/ngrok/ngrok.yml (same URL as azure-function-app,
# upstream port 8790). The free domain can only be online once, so stop any other tunnel on it first.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="page-hemiopic-undesignedly.ngrok-free.dev"
PORT=8790
ENDPOINT="truepayee"
LOG="$ROOT/state/mcp_http.log"

mkdir -p "$ROOT/state"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $PORT is already in use. Stop whatever is on it (lsof -iTCP:$PORT) and try again." >&2
    exit 1
fi

"$ROOT/.venv/bin/python" "$ROOT/truepayee/mcp_server.py" --http --port "$PORT" --public-host "$HOST" >"$LOG" 2>&1 &
SERVER=$!
cleanup() { kill "$SERVER" 2>/dev/null || true; wait "$SERVER" 2>/dev/null || true; echo "Stopped the TruePayee server."; }
trap cleanup EXIT
trap 'exit 130' INT TERM

for _ in $(seq 1 50); do
    lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 && break
    kill -0 "$SERVER" 2>/dev/null || break
    sleep 0.2
done
if ! lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "The TruePayee server didn't start. Its log ($LOG):" >&2
    tail -20 "$LOG" >&2
    exit 1
fi

echo
echo "TruePayee MCP server is up on port $PORT (log: $LOG)."
grep -o "https://$HOST/mcp/[^ ]*" "$LOG" | head -1 | sed 's/^/Custom connector URL (keep it private): /'
echo "Starting the ngrok tunnel. Ctrl-C stops the tunnel and the server."
echo
sleep 2
ngrok start "$ENDPOINT"

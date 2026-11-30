#!/usr/bin/env bash
# `make dev`: everything for local development in one command (D-057).
#   Postgres in Docker -> migrations -> SIMULATED demo seed -> API (:8000, auto-reload) and
#   dashboard (:5174), with combined, prefixed logs. Ctrl+C stops all of it (the database
#   keeps its data in a Docker volume).
# The API always uses the local Docker database here, whatever DATABASE_URL in .env says.
# Written for macOS's bash 3.2: no `wait -n`, no associative arrays.

cd "$(dirname "$0")/.." || exit 1

API_PORT=8000
WEB_PORT=5174
DB_PORT=5432
CONTAINER=experimentlab-postgres
LOCAL_DB="postgresql://experimentlab:experimentlab@localhost:${DB_PORT}/experimentlab"

bold=$'\033[1m'; red=$'\033[1;31m'; green=$'\033[1;32m'; off=$'\033[0m'
say() { printf '%s[dev]%s %s\n' "$bold" "$off" "$*"; }
fail() { printf '%s[dev] %s%s\n' "$red" "$*" "$off" >&2; exit 1; }

# --- preflight: one clear sentence for each thing that can be wrong -------------------------
command -v docker >/dev/null 2>&1 || fail "Docker isn't installed. Install Docker Desktop (free for personal use), open it, then run make dev again."
command -v uv >/dev/null 2>&1 || fail "uv isn't installed. Install it with: curl -LsSf https://astral.sh/uv/install.sh | sh, then run make dev again."
command -v npm >/dev/null 2>&1 || fail "Node.js isn't installed. Install it from https://nodejs.org (LTS), then run make dev again."
docker info >/dev/null 2>&1 || fail "Docker isn't running. Open Docker Desktop, wait until it says it's running, then run make dev again."

port_owner() {  # "<command> (pid N)" listening on port $1, or nothing
  lsof -nP -iTCP:"$1" -sTCP:LISTEN -Fpc 2>/dev/null \
    | awk '/^p/ { pid = substr($0, 2) } /^c/ { print substr($0, 2) " (pid " pid ")"; exit }'
}
for port in $API_PORT $WEB_PORT; do
  owner=$(port_owner "$port")
  [ -z "$owner" ] || fail "Port $port is already in use by $owner. Stop it (kill ${owner##*pid }, then run make dev again."
done
if [ -z "$(docker ps -q --filter "name=^${CONTAINER}$" --filter status=running)" ]; then
  owner=$(port_owner "$DB_PORT")
  [ -z "$owner" ] || fail "Port $DB_PORT is already in use by $owner, so the local database can't start. Stop it, then run make dev again."
fi

# --- first run: config and dependencies ------------------------------------------------------
if [ ! -f .env ]; then
  cp .env.example .env
  say "Created .env from .env.example. No admin token is set, so the dashboard runs in sandbox mode."
fi
if [ ! -d api/.venv ]; then say "Installing API dependencies (first run)..."; (cd api && uv sync -q) || fail "Installing API dependencies failed (see above)."; fi
if [ ! -d web/node_modules ]; then say "Installing dashboard dependencies (first run)..."; (cd web && npm install --no-audit --no-fund --loglevel=error) || fail "Installing dashboard dependencies failed (see above)."; fi

# --- database ---------------------------------------------------------------------------------
say "Starting Postgres in Docker (the first run downloads the image)..."
docker compose up -d --wait >/dev/null 2>&1 || fail "Postgres didn't start. Run docker compose up -d --wait to see why, then run make dev again."

export DATABASE_URL="$LOCAL_DB"
export EXPERIMENTLAB_DASHBOARD_ORIGIN="http://localhost:${WEB_PORT}"
export PYTHONUNBUFFERED=1

(cd api && uv run -q --env-file ../.env python -m app.migrate) || fail "Migrations failed (see above)."
(cd api && uv run -q --env-file ../.env python -m scripts.seed_demo) 2>&1 | sed 's/^/[dev] /'
[ "${PIPESTATUS[0]}" = 0 ] || fail "Seeding the demo failed (see above)."

# --- API and dashboard, logs combined -----------------------------------------------------------
kill_tree() {  # stop a process and everything it started
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$child"; done
  kill -TERM "$1" 2>/dev/null
}
stopping=0
cleanup() {
  [ "$stopping" = 1 ] && return
  stopping=1
  trap - INT TERM EXIT
  echo
  say "Stopping the API, the dashboard and Postgres..."
  [ -n "$API_PID" ] && kill_tree "$API_PID"
  [ -n "$WEB_PID" ] && kill_tree "$WEB_PID"
  wait 2>/dev/null
  docker compose stop >/dev/null 2>&1
  say "Stopped. The database keeps its data; run make dev to start again."
}
trap cleanup EXIT
trap 'cleanup; exit 0' INT TERM  # Ctrl+C is the normal way to stop: exit cleanly

prefix() { awk -v p="$1" '{ print p $0; fflush() }'; }

(cd api && exec uv run -q --env-file ../.env uvicorn app.main:create_app --factory --reload --port "$API_PORT") \
  > >(prefix "[api] ") 2>&1 &
API_PID=$!
(cd web && exec npx vite --port "$WEB_PORT" --strictPort) > >(prefix "[web] ") 2>&1 &
WEB_PID=$!

# Wait until both answer, then say where to go.
ready=0
for _ in $(seq 1 120); do
  kill -0 "$API_PID" 2>/dev/null || fail "The API stopped while starting (see the [api] lines above)."
  kill -0 "$WEB_PID" 2>/dev/null || fail "The dashboard stopped while starting (see the [web] lines above)."
  if curl -sf -m 2 "http://localhost:${API_PORT}/health" >/dev/null 2>&1 \
     && curl -sf -m 2 -o /dev/null "http://localhost:${WEB_PORT}/app" 2>/dev/null; then
    ready=1; break
  fi
  sleep 0.5
done
[ "$ready" = 1 ] || fail "The API or the dashboard didn't answer within 60 seconds (see the logs above)."
printf '\n%s[dev] Ready. Open http://localhost:%s/app%s  (Ctrl+C stops everything)\n\n' "$green" "$WEB_PORT" "$off"

# Keep running until Ctrl+C, or until either process exits (then stop the other).
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do sleep 1; done
kill -0 "$API_PID" 2>/dev/null || say "The API exited (see the [api] lines above)."
kill -0 "$WEB_PID" 2>/dev/null || say "The dashboard exited (see the [web] lines above)."
exit 1

#!/usr/bin/env bash
# Real stack for the e2e/*_real.js scripts: a fresh PostgreSQL database (migrated + seeded with synthetic data),
# FastAPI (uvicorn, API role ehr_app under RLS, mock scribe, stub clearinghouse, APP_MODE=test), and the
# production Next.js server (`next build` + `next start`, NOT the demo build) forwarding /api/* to FastAPI.
# Needs: a Postgres superuser URL in EHR_TEST_ADMIN_URL, Python with ehr/backend's requirements, node + npm ci done
# in ehr/web, Playwright on NODE_PATH, psql. Usage (from ehr/web): bash e2e/real_stack.sh
#   E2E_SCRIPTS="a.js b.js"  only these      E2E_LANES=3  so many scripts at the same time (default 1)
#   E2E_REBUILD=1  build the web app anew    E2E_HOLD=1   one script; the stack stays up afterwards (debugging)
#   E2E_READER="a.js"  scripts whose API looks for a language model (reader_real.js plays that server; for others nobody answers)
#   E2E_SPEAKS="a.js"  scripts that need the processor for themselves (the real speech model): never two of them at the same time
#   E2E_AMBIENT="a.js"  scripts whose API has the listening mode on (AMBIENT_ENABLED=1 before the command: all of them)
# Every script gets a database and an API of its OWN (a copy of the freshly seeded one), so it does not matter which
# scripts ran before it or run beside it, and none of them shares the real limit of 30 sign-ins per address in 15 minutes
# (the limit itself stays on; auth_real.js tests it). Scripts that fail do not stop the others; all are named at the end.
set -euo pipefail
cd "$(dirname "$0")/.."
WEB=$PWD
ADMIN=${EHR_TEST_ADMIN_URL:-postgresql://postgres:postgres@localhost/postgres}
HOST=$(echo "$ADMIN" | sed -E 's|.*@([^/]+)/.*|\1|')
owner() { echo "$ADMIN" | sed -E "s|/[^/]*$|/$1|"; }
API_PORT=${API_PORT:-8000}; WEB_PORT=${WEB_PORT:-3000}; LANES=${E2E_LANES:-1}
LOGS=${E2E_LOGS:-/tmp/e2e-real-logs}; mkdir -p "$LOGS"
WORK=$(mktemp -d)   # the queue, and one copy of the built app per lane
# each server runs in its own process group (setsid), so the whole group (npx -> next-server) is stopped at exit
trap 'for p in $(cat "$WORK"/*.pid 2>/dev/null); do kill -- -"$p" 2>/dev/null || true; done; rm -rf "$WORK"' EXIT
up() {   # up <address> <log>: wait until a server answers
  for _ in $(seq 300); do curl -sf -o /dev/null "$1" && return; sleep 0.2; done; echo "not up: $1"; tail -n 50 "$2"; return 1; }

if [ ! -f .next/BUILD_ID ] || [ -f out/index.html ] || [ "${E2E_REBUILD:-0}" = 1 ]; then
  rm -rf .next out; API_URL="http://localhost:$API_PORT" npx next build >"$LOGS/build.log" 2>&1 || { tail -n 50 "$LOGS/build.log"; exit 1; }
fi &
build=$!
psql "$ADMIN" -q -c "DROP DATABASE IF EXISTS ehr_e2e_seed WITH (FORCE)" -c "CREATE DATABASE ehr_e2e_seed"
(cd ../backend && EHR_DEMO_TIME_ZONE=UTC python -c "from app import migrate, seed; migrate.migrate('$(owner ehr_e2e_seed)'); seed.seed('$(owner ehr_e2e_seed)')")
wait "$build"

one() {   # one <lane> <script>: a fresh database, an API on it, then the script; 0 = it passed
  local lane=$1 s=$2 db=ehr_e2e_$1 api=$((API_PORT + $1)) logs="$LOGS/${2%.js}" r=0
  mkdir -p "$logs"; ln -sf "$LOGS/web$lane.log" "$logs/web.log"; bash "$WEB/e2e/one_day.sh"   # privacy_real.js reads both logs
  PGOPTIONS='-c client_min_messages=warning' psql "$ADMIN" -q -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $db WITH (FORCE)" -c "CREATE DATABASE $db TEMPLATE ehr_e2e_seed" || return 1
  # the scripts get the API's signing key so refresh_real.js can make an EXPIRED access token for a real session
  E2E_JWT_SECRET="e2e-only-secret-$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"; export E2E_JWT_SECRET
  local flags=(AMBIENT_ENABLED=${AMBIENT_ENABLED:-} ASSISTANT_MODEL_URL= ASSISTANT_MODEL_KEY=)
  [[ " ${E2E_READER:-} " != *" $s "* ]] || flags+=("ASSISTANT_MODEL_URL=http://localhost:$((8099 + lane))" ASSISTANT_MODEL_KEY=e2e-key)
  [[ " ${E2E_AMBIENT:-} " != *" $s "* ]] || flags+=(AMBIENT_ENABLED=1)
  (cd ../backend && exec env APP_MODE=test DATABASE_URL="postgresql://ehr_app:ehr_app_dev@$HOST/$db" JWT_SECRET="$E2E_JWT_SECRET" \
    "${flags[@]}" setsid python -m uvicorn "${E2E_APP:-app.main:app}" --no-proxy-headers --timeout-keep-alive 75 --port "$api" >"$logs/api.log" 2>&1) & echo $! >"$WORK/api$lane.pid"
  up "http://localhost:$api/docs" "$logs/api.log" || return 1
  E2E_WEB="http://localhost:$((WEB_PORT + lane))" E2E_OWNER_URL="$(owner "$db")" E2E_LOGS="$logs" E2E_MODEL_PORT=$((8099 + lane)) \
    node "$WEB/e2e/$s" || { r=1; echo "--- the API's last lines:"; tail -n 25 "$logs/api.log"; }
  if [ "${E2E_HOLD:-0}" = 1 ]; then echo "stack up (E2E_JWT_SECRET=$E2E_JWT_SECRET)"; sleep infinity; fi
  kill -- -"$(cat "$WORK/api$lane.pid")" 2>/dev/null || true; rm -f "$WORK/api$lane.pid"; wait "$!" 2>/dev/null || true
  return $r
}
lane() {   # takes the next script off the queue until there is none left
  local n=$1 s t out; local dir="$WORK/web$n"
  # the API's address is written into the build: each lane serves a copy that names its own API
  mkdir "$dir" && cp -r .next "$dir/.next" && ln -s "$WEB"/{node_modules,public,package.json,next.config.mjs} "$dir/"
  sed -i "s|http://localhost:$API_PORT/|http://localhost:$((API_PORT + n))/|g" "$dir/.next/routes-manifest.json"
  # 60 s: some scripts stand still while they make a picture, and the server must not hang up on them meanwhile (it does after 5 s)
  (cd "$dir" && API_URL="http://localhost:$((API_PORT + n))" exec setsid npx next start -p $((WEB_PORT + n)) --keepAliveTimeout 60000 >"$LOGS/web$n.log" 2>&1) & echo $! >"$WORK/web$n.pid"
  up "http://localhost:$((WEB_PORT + n))/" "$LOGS/web$n.log" || { echo "lane $n" >>"$WORK/failed"; return; }
  next() { flock "$WORK/lock" sh -c 'head -n 1 "$1"; sed -i 1d "$1"' - "$1"; }
  # Only the first lane takes the scripts that speak, and takes them first. Until they are done only ONE lane works beside it: with two, a slower machine of GitHub
  # understood the words after 8 s, too late for the answer to be said aloud, and main was red twice in a row (2027-01-02). If the first lane breaks off, nobody waits for it.
  [ "$n" -lt 2 ] || while [ ! -e "$WORK/spoken" ] && kill -0 "${lanes[0]}" 2>/dev/null; do sleep 1; done
  while s=$([ "$n" != 0 ] || next "$WORK/speaks"); [ -n "$s" ] || { [ "$n" != 0 ] || touch "$WORK/spoken"; s=$(next "$WORK/queue"); }; [ -n "$s" ]; do
    t=$SECONDS; out="$WORK/$s.out"; [ "${E2E_HOLD:-0}" = 1 ] && out=/dev/stdout
    # what a script says is printed in one piece when it has ended (GitHub folds it, unless it failed)
    if one "$n" "$s" >"$out" 2>&1; then
      { flock 9; echo "::group::$s: passed after $((SECONDS - t)) s"; cat "$WORK/$s.out"; echo "::endgroup::"; echo "$s" >>"$WORK/passed"; } 9>"$WORK/print"
    else
      { flock 9; echo "===== $s: FAILED after $((SECONDS - t)) s"; cat "$WORK/$s.out"; echo "$s" >>"$WORK/failed"; } 9>"$WORK/print"
    fi
  done
}

ALL=(${E2E_SCRIPTS:-recalls_real.js followups_real.js tasks_real.js auth_real.js sessions_real.js staff_real.js refresh_real.js refresh_recovery_real.js imaging_real.js unsigned_real.js privacy_real.js access_real.js lost_answer_real.js intake_real.js machine_files_real.js arrivals_real.js front_desk_real.js join_charts_real.js claims_real.js payments_real.js statements_real.js prices_real.js second_insurer_real.js})
for s in ${E2E_READER:-} ${E2E_AMBIENT:-} ${E2E_SPEAKS:-}; do   # a name misspelled there would switch nothing on, and nobody would know
  [[ " ${ALL[*]} " == *" $s "* ]] || { echo "$s stands in E2E_READER, E2E_AMBIENT or E2E_SPEAKS but is not among the scripts"; exit 1; }; done
for s in "${ALL[@]}"; do [[ " ${E2E_SPEAKS:-} " == *" $s "* ]] && echo "$s" >>"$WORK/speaks" || echo "$s" >>"$WORK/queue"; done; touch "$WORK/speaks" "$WORK/queue"; touch "$WORK/failed" "$WORK/passed"
lanes=()
for i in $(seq 0 $((LANES - 1))); do lane "$i" & lanes+=($!); done
broken=0; for p in "${lanes[@]}"; do wait "$p" || { broken=1; echo "a lane broke off"; }; done
# a script counts as passed only when it said so itself: one that never ran, or a lane that broke, is a failure
missing=$(printf '%s\n' "${ALL[@]}" | sort | comm -23 - <(sort "$WORK/passed"))
[ -z "$missing" ] && [ ! -s "$WORK/failed" ] && [ "$broken" = 0 ] || { echo "FAILED, or never run:" $missing; exit 1; }
echo "all ${#ALL[@]} scripts passed"

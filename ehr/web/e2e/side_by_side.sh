#!/usr/bin/env bash
# Runs checks that have nothing to do with each other at the same time, so many at once:
#   bash e2e/side_by_side.sh 3 'node e2e/demo.js' 'E2E_BASE=http://localhost:8766/x node e2e/demo_talk.js'
# What each one says is printed in one piece when it has ended (GitHub folds it, unless it failed). All of them run, also after
# a failure; it fails if any of them failed or never ran, and names them at the end.
set -uo pipefail
n=$1; shift
[ $# -gt 0 ] || { echo "nothing to run"; exit 1; }
OUT=$(mktemp -d); export OUT
one() {
  local t=$SECONDS out; out=$(mktemp -p "$OUT")
  if bash -c "$1" >"$out" 2>&1; then
    { flock 9; echo "::group::$1: passed after $((SECONDS - t)) s"; cat "$out"; echo "::endgroup::"; echo "$1" >>"$OUT/passed"; } 9>"$OUT/lock"
  else
    { flock 9; echo "===== $1: FAILED after $((SECONDS - t)) s"; cat "$out"; } 9>"$OUT/lock"
  fi
}
export -f one; touch "$OUT/passed"
printf '%s\0' "$@" | xargs -0 -n 1 -P "$n" bash -c 'one "$1"' -
failed=$(printf '%s\n' "$@" | sort | comm -23 - <(sort "$OUT/passed")); rm -rf "$OUT"
[ -z "$failed" ] || { echo "FAILED:"; echo "$failed"; exit 1; }
echo "all $# passed"

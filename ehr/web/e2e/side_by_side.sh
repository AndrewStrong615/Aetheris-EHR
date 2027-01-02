#!/usr/bin/env bash
# Runs checks that have nothing to do with each other at the same time, so many at once:
#   bash e2e/side_by_side.sh 3 'node e2e/demo.js' 'E2E_BASE=http://localhost:8766/x node e2e/demo_talk.js'
# What each one says is printed in one piece when it has ended (GitHub folds it, unless it failed). All of them run, also after
# a failure; it fails if any of them failed or never ran, and names them at the end.
#   SPEAKS="a.js b.js" before the command: checks that hold one of these words need the real speech model, and the answer has to
# come in time. They go first and one after the other, with only ONE other check beside them, as in real_stack.sh: with two beside
# it, an answer took 10 to 19 s on GitHub's machines instead of 5, and main was red twice in a row (2027-01-02).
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
touch "$OUT/passed"
for w in ${SPEAKS:-}; do [[ "$*" == *"$w"* ]] || { echo "$w stands in SPEAKS but is not among the checks"; exit 1; }; done   # a misspelled name would switch nothing on, and nobody would know
for c in "$@"; do q=queue; for w in ${SPEAKS:-}; do [[ "$c" != *"$w"* ]] || q=speaks; done; echo "$c" >>"$OUT/$q"; done; touch "$OUT/queue" "$OUT/speaks"
next() { flock "$OUT/take" sh -c 'head -n 1 "$1"; sed -i 1d "$1"' - "$OUT/$1"; }      # takes the next one off the list
lane() {
  local c
  if [ "$1" = 0 ]; then while c=$(next speaks); [ -n "$c" ]; do one "$c"; done; touch "$OUT/spoken"; fi
  [ "$1" -lt 2 ] || while [ ! -e "$OUT/spoken" ] && kill -0 "${lanes[0]}" 2>/dev/null; do sleep 1; done      # if the first lane breaks off, nobody waits for it
  while c=$(next queue); [ -n "$c" ]; do one "$c"; done
}
lanes=(); for i in $(seq 0 $((n - 1))); do lane "$i" & lanes+=($!); done; wait
failed=$(printf '%s\n' "$@" | sort | comm -23 - <(sort "$OUT/passed")); rm -rf "$OUT"
[ -z "$failed" ] || { echo "FAILED:"; echo "$failed"; exit 1; }
echo "all $# passed"

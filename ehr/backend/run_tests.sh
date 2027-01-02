#!/usr/bin/env bash
# The whole backend suite, in parallel: one group of test files per PostgreSQL server, so no two groups ever share a
# database. Every test file under tests/ lands in exactly one group (a new file needs no entry anywhere).
#   EHR_TEST_ADMIN_URLS="postgresql://postgres:postgres@localhost:5432/postgres postgresql://...:5441/postgres" bash run_tests.sh
# EHR_TEST_SHARD=2/3 runs the second third only: GitHub gives each third to a machine of its own, together they are the whole suite.
# With one server and no shard it is the plain `pytest`. Fails if any group fails; each group's full log is printed.
set -uo pipefail
cd "$(dirname "$0")"
read -ra URLS <<<"${EHR_TEST_ADMIN_URLS:-${EHR_TEST_ADMIN_URL:?a Postgres superuser URL}}"
[ "${#URLS[@]}" -gt 0 ] || { echo "no Postgres server given"; exit 1; }
LOGS=$(mktemp -d); export APP_MODE=test PYTHONPATH=. PYTHONUNBUFFERED=1
SHARD=${EHR_TEST_SHARD:-1/1}; SHARDS=${SHARD#*/}; SHARD=${SHARD%/*}
[[ "$SHARD" =~ ^[1-9]$ && "$SHARDS" =~ ^[1-9]$ && "$SHARD" -le "$SHARDS" ]] || { echo "EHR_TEST_SHARD must be like 2/3"; exit 1; }
# these parts of a very long file count as files of their own, so that one group does not wait for it alone (tests that need each other stay together, with a comma)
PARTS=(tests/test_demo_assistant.py::test_get_ready_on_random_days
  tests/test_demo_assistant.py::test_random_charts,tests/test_demo_assistant.py::test_the_random_charts_held_every_kind_of_line)
# Which file goes to which group: the longest first, each to the group that has the least so far. A file counts one second for 50 lines; those
# that take much longer than that stand here with the seconds they took (`pytest --durations=0`). A file that is not named here still runs, and a
# wrong number only spreads the work badly: some group then takes longer than the rest.
SECONDS_OF="tests/test_demo_assistant.py::test_random_charts=170 tests/test_demo_assistant.py::test_get_ready_on_random_days=120 tests/test_wrong_chart.py=107 tests/test_drug_resend.py=99 tests/test_clean_claims.py=85 tests/test_second_insurer.py=63 tests/test_demo_engine.py=59 tests/test_ask_all.py=55 tests/test_calls.py=54 tests/test_demo_assistant.py=50 tests/test_summary.py=43 tests/test_ask_insurer.py=35 tests/test_listen_sentences.py=43 tests/test_kept.py=43 tests/test_statements.py=39 tests/test_sessions.py=39 tests/test_staff.py=36 tests/test_auth_throttle.py=33 tests/test_letters.py=33 tests/test_imaging.py=32 tests/test_test_results.py=32 tests/test_unchanged.py=31 tests/test_drug_history.py=28 tests/test_next_time.py=28 tests/test_portal_messages.py=24 tests/test_record_copy.py=28 tests/test_separate_charts.py=26 tests/test_backup.py=24 tests/test_asked_again.py=24 tests/test_glasses.py=23 tests/test_papers.py=22 tests/test_additions.py=21 tests/test_authz.py=20 tests/test_drop_schedule.py=18 tests/test_same_again_second.py=17 tests/test_hours.py=17 tests/test_corrections.py=17 tests/test_saves.py=16 tests/test_reader.py=11"
TIMED_SECONDS=10   # the last shard also runs the TIMED tests below, one after the other: its groups get that much less (they take about 45 s, but with 45 here the last shard was done a minute and a half before the others)
{ find tests -name 'test_*.py' -print0 | xargs -0 wc -l | awk '$2 != "total" { print $1 / 50, $2 }'; printf '0 %s\n' "${PARTS[@]}"; } \
  | awk -v took="$SECONDS_OF" 'BEGIN { n = split(took, m, " "); for (i = 1; i <= n; i++) { split(m[i], x, "="); s[x[1]] = x[2] } } { split($2, x, ","); print (x[1] in s ? s[x[1]] : $1), $2 }' \
  | sort -k1,1nr -k2 | awk -v per="${#URLS[@]}" -v shards="$SHARDS" -v timed="$TIMED_SECONDS" 'BEGIN { n = per * shards; if (shards > 1) for (i = n - per; i < n; i++) has[i] = timed }
      { g = 0; for (i = 1; i < n; i++) if (has[i] < has[g]) g = i; has[g] += $1; print g, $2, int(has[g]) }' >"$LOGS/files"
# the tests that time the code run alone, once the groups are done: beside them they would time how busy the machine is
TIMED=(tests/test_unchanged.py::test_long_and_odd_input_is_quick
  tests/test_scribe_review.py::test_review_is_fast_enough_to_be_invisible
  tests/test_agreement.py::test_a_very_long_assessment_is_judged_quickly
  tests/test_said_risks.py::test_a_long_dictation_is_read_quickly
  tests/test_directions.py::test_long_dictation_without_punctuation_stays_fast
  tests/test_exam_details.py::test_long_and_odd_input_is_quick
  tests/test_normal_exam.py::test_long_and_odd_input_is_quick
  tests/test_said_findings.py::test_long_and_odd_input_is_quick
  tests/test_two_eyes.py::test_long_and_odd_input_is_quick
  tests/test_left_out.py::test_long_and_odd_input_is_quick
  tests/test_drug_safety.py::test_long_and_odd_input_is_quick
  tests/test_diagnosis_search.py::test_a_very_long_assessment_answers_in_time
  tests/test_test_results.py::test_long_and_odd_input_is_quick
  tests/test_refraction.py::test_long_dictations_take_no_time
  tests/test_documents.py::test_a_hostile_page_is_read_in_time
  tests/test_calls.py::test_odd_input_is_quick
  tests/test_plan_lines.py::test_long_and_odd_input_is_quick
  tests/test_papers.py::test_long_and_odd_input_is_quick
  tests/test_told_meds.py::test_long_and_odd_input_is_quick
  tests/test_drop_schedule.py::test_a_long_sentence_is_read_at_once
  tests/test_missing_tests.py::test_a_clinic_full_of_them_is_quick
  tests/test_bring_over.py::test_ten_thousand_patients_are_quick
  tests/test_owner.py::test_a_large_clinic_is_counted_in_a_moment
  tests/ambient/test_review_round12.py::test_ingest_cost_does_not_grow_with_the_length_of_the_visit
  tests/ambient/test_review_round12.py::test_a_draft_with_nothing_new_is_served_from_the_last_one
  tests/ambient/test_review_round12.py::test_untimed_segments_are_joined_and_ingest_stays_cheap)
pids=()
for i in "${!URLS[@]}"; do
  g=$(((SHARD - 1) * ${#URLS[@]} + i)); files=() skip=("${TIMED[@]}")
  mapfile -t mine < <(awk -v g="$g" '$1 == g { print $2 }' "$LOGS/files")
  for f in "${mine[@]}"; do   # a part whose file is in the same group runs with the file
    [[ "$f" == *::* && " ${mine[*]} " == *" ${f%%::*} "* ]] || files+=(${f//,/ }); done
  for f in "${PARTS[@]}"; do [[ " ${mine[*]} " == *" $f "* ]] || skip+=(${f//,/ }); done   # it is in another group
  EHR_TEST_ADMIN_URL=${URLS[$i]} python -m pytest -v -p no:cacheprovider -o faulthandler_timeout=120 --durations=15 "${skip[@]/#/--deselect=}" "${files[@]}" >"$LOGS/$i.log" 2>&1 &
  pids+=($!)
done
bad=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || bad=1
  echo "::group::tests, group $((i + 1))"; cat "$LOGS/$i.log"; echo "::endgroup::"
done
if [ "$SHARD" = "$SHARDS" ]; then
  EHR_TEST_ADMIN_URL=${URLS[0]} python -m pytest -v -p no:cacheprovider "${TIMED[@]}" >"$LOGS/timed.log" 2>&1 || bad=1
  cat "$LOGS/timed.log"
fi
grep -hE '^(FAILED|ERROR) ' "$LOGS"/*.log
tail -qn 1 "$LOGS"/*.log
exit $bad

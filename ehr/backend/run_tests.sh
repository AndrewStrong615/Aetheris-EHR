#!/usr/bin/env bash
# The whole backend suite, in parallel: one group of test files per PostgreSQL server, so no two groups ever share a
# database. Every test file under tests/ lands in exactly one group (a new file needs no entry anywhere).
#   EHR_TEST_ADMIN_URLS="postgresql://postgres:postgres@localhost:5432/postgres postgresql://...:5441/postgres" bash run_tests.sh
# With one server it is the plain `pytest`. Fails if any group fails; each group's full log is printed.
set -uo pipefail
cd "$(dirname "$0")"
read -ra URLS <<<"${EHR_TEST_ADMIN_URLS:-${EHR_TEST_ADMIN_URL:?a Postgres superuser URL}}"
[ "${#URLS[@]}" -gt 0 ] || { echo "no Postgres server given"; exit 1; }
LOGS=$(mktemp -d); export APP_MODE=test PYTHONPATH=. PYTHONUNBUFFERED=1
# Which file goes to which server: the longest first, each to the group that has the least so far. A file counts by its lines (about 30 a second);
# a few short files run far longer than that and say here how much more they count, else one group takes twice as long as the rest (on
# GitHub it ran into the time limit). A file that is not named here still runs: this only spreads the work.
MORE="tests/test_demo_assistant.py=12000 tests/test_wrong_chart.py=2400 tests/test_drug_resend.py=2400 tests/test_clean_claims.py=1400 tests/test_ask_all.py=1300 tests/test_listen_sentences.py=1000 tests/test_second_insurer.py=900 tests/test_demo_engine.py=900 tests/test_kept.py=900 tests/test_asked_again.py=800 tests/test_statements.py=700"
find tests -name 'test_*.py' -print0 | xargs -0 wc -l | awk -v more="$MORE" 'BEGIN { n = split(more, m, " "); for (i = 1; i <= n; i++) { split(m[i], x, "="); extra[x[1]] = x[2] } } $2 != "total" { print $1 + extra[$2], $2 }' \
  | sort -k1,1nr -k2 | awk -v n="${#URLS[@]}" '{ g = 0; for (i = 1; i < n; i++) if (has[i] < has[g]) g = i; has[g] += $1; print g, $2 }' >"$LOGS/files"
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
  tests/test_calls.py::test_odd_input_is_quick
  tests/test_plan_lines.py::test_long_and_odd_input_is_quick
  tests/test_papers.py::test_long_and_odd_input_is_quick
  tests/test_told_meds.py::test_long_and_odd_input_is_quick
  tests/test_drop_schedule.py::test_a_long_sentence_is_read_at_once
  tests/test_missing_tests.py::test_a_clinic_full_of_them_is_quick
  tests/test_bring_over.py::test_ten_thousand_patients_are_quick
  tests/ambient/test_review_round12.py::test_ingest_cost_does_not_grow_with_the_length_of_the_visit
  tests/ambient/test_review_round12.py::test_a_draft_with_nothing_new_is_served_from_the_last_one
  tests/ambient/test_review_round12.py::test_untimed_segments_are_joined_and_ingest_stays_cheap)
pids=()
for i in "${!URLS[@]}"; do
  mapfile -t files < <(awk -v i="$i" '$1 == i { print $2 }' "$LOGS/files")
  EHR_TEST_ADMIN_URL=${URLS[$i]} python -m pytest -v -p no:cacheprovider -o faulthandler_timeout=120 "${TIMED[@]/#/--deselect=}" "${files[@]}" >"$LOGS/$i.log" 2>&1 &
  pids+=($!)
done
bad=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || bad=1
  echo "::group::tests, group $((i + 1))"; cat "$LOGS/$i.log"; echo "::endgroup::"
done
EHR_TEST_ADMIN_URL=${URLS[0]} python -m pytest -v -p no:cacheprovider "${TIMED[@]}" >"$LOGS/timed.log" 2>&1 || bad=1
cat "$LOGS/timed.log"
grep -hE '^(FAILED|ERROR) ' "$LOGS"/*.log
tail -qn 1 "$LOGS"/*.log
exit $bad

"""PR 65 review, item 2: every endpoint, every role, other clinics, and row-level security in the database itself.

The expected policy is written out here by hand (not read from the code), so a route whose roles change, or a new
route nobody added to POLICY, fails this file.
"""
import base64
import datetime as dt
import uuid

import psycopg
import pytest

from app import config, main, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase3 import FakeRedis
from tests.test_imaging import PNG
from tests import paper_maker

ROLES = ("provider", "technician", "frontdesk", "biller", "admin")
ALL = set(ROLES)
DESK = {"frontdesk", "admin"}
SHOP = {"frontdesk", "technician", "admin"}
FRONT = {"frontdesk", "provider", "technician", "admin"}
CLIN = {"provider", "technician", "admin"}

# (method, path): roles that get past the role check. Everything else must answer 403.
POLICY = {
    ("GET", "/status"): ALL,
    ("GET", "/providers"): FRONT,
    ("POST", "/patients"): FRONT,
    ("PATCH", "/patients/{patient_id}"): FRONT,
    ("POST", "/patients/{patient_id}/correct"): FRONT,                    # test_patients
    ("GET", "/chart-doubles"): {"frontdesk", "admin"},                    # two charts of one person: test_join_charts
    ("POST", "/patients/{patient_id}/apart"): {"frontdesk", "admin"},
    ("GET", "/patients/{patient_id}/join/{other}"): {"frontdesk", "admin"},
    ("POST", "/patients/{patient_id}/join"): {"frontdesk", "admin"},
    ("POST", "/chart-joins/{join_id}/separate"): {"frontdesk", "admin"},
    ("POST", "/patients/search"): FRONT | {"biller"},
    ("GET", "/patients/{patient_id}"): FRONT | {"biller"},
    ("POST", "/patients/{patient_id}/allergies"): FRONT,
    ("POST", "/patients/{patient_id}/medications"): FRONT,
    ("POST", "/patients/{patient_id}/asked"): FRONT,
    ("POST", "/allergies/{allergy_id}/remove"): CLIN,
    ("POST", "/problems/{problem_id}/end"): CLIN,
    ("POST", "/medications/{med_id}/stop"): CLIN,
    ("POST", "/medications/{med_id}/use"): CLIN,                              # tested in test_told_meds
    ("POST", "/patients/{patient_id}/problems"): CLIN,
    ("POST", "/patients/{patient_id}/treatments"): CLIN,             # injections and lasers: test_treatments
    ("POST", "/treatments/{treatment_id}/fill"): CLIN,
    ("POST", "/patients/{patient_id}/iop-target"): {"provider"},             # the target pressure: test_pressure
    ("GET", "/letters/{letter_id}"): FRONT,                       # the front desk prints it: test_letters
    ("POST", "/letters/{letter_id}/sent"): FRONT,
    ("GET", "/papers/{paper_id}"): FRONT,                         # a note for work, or the facts for the insurer: test_papers
    ("POST", "/papers/{paper_id}/told"): FRONT,
    ("POST", "/papers/{paper_id}/given"): FRONT,
    ("POST", "/papers/{paper_id}/send"): FRONT,                   # to the insurer electronically: test_ask_insurer
    ("GET", "/encounters/{encounter_id}/summary"): FRONT,         # the page the patient takes home: test_summary
    ("POST", "/encounters/{encounter_id}/summary/printed"): FRONT,
    ("GET", "/patients/{patient_id}/record-copies"): FRONT,       # a copy of the record for the patient: test_record_copy
    ("POST", "/patients/{patient_id}/record-copies"): FRONT,
    ("POST", "/record-copies/{copy_id}/given"): FRONT,
    ("POST", "/saves/{number}/settle"): {"provider", "technician", "frontdesk", "biller", "admin"},   # only one's own saves: test_saves
    ("GET", "/patients/{patient_id}/contact-lenses"): FRONT, ("GET", "/encounters/{encounter_id}/contact-lenses"): FRONT, ("POST", "/encounters/{encounter_id}/contact-lenses"): {"provider"},      # test_contact_lenses
    ("GET", "/clinic/tablet"): FRONT, ("PUT", "/clinic/tablet"): {"admin"},       # the patient checks in on a tablet, all eight: test_tablet
    ("POST", "/encounters/{encounter_id}/tablet"): FRONT, ("POST", "/tablet-checkins/{checkin_id}/contact"): FRONT,
    ("GET", "/patients/{patient_id}/consents"): FRONT, ("POST", "/patients/{patient_id}/consents"): FRONT, ("GET", "/consents/{consent_id}"): FRONT, ("POST", "/consents/{consent_id}/paper"): FRONT,      # consent forms: test_consents
    ("GET", "/texts"): DESK, ("POST", "/texts/{text_id}/over"): DESK, ("POST", "/texts/{text_id}/doctors"): DESK, ("GET", "/patients/{patient_id}/texts"): DESK, ("PUT", "/patients/{patient_id}/texts"): DESK,      # texts before a visit: test_reminders
    ("POST", "/patients/{patient_id}/texts/answer"): DESK, ("POST", "/appointments/{appointment_id}/confirm"): DESK, ("GET", "/clinic/reminders"): DESK, ("PUT", "/clinic/reminders"): {"admin"},
    ("POST", "/consents/{consent_id}/end"): FRONT, ("GET", "/clinic/consents"): FRONT, ("PUT", "/clinic/consents"): {"admin"}, ("GET", "/consent-forms"): {"admin"}, ("PUT", "/consent-forms/{form}"): {"admin"},
    ("GET", "/clinic/glasses-shop"): SHOP, ("PUT", "/clinic/glasses-shop"): {"admin"}, ("GET", "/glasses-shop"): SHOP, ("GET", "/glasses-shop/open"): SHOP, ("GET", "/patients/{patient_id}/glasses"): SHOP,      # the glasses shop, nothing for doctors: test_glasses_shop
    ("POST", "/encounters/{encounter_id}/glasses-orders"): SHOP, ("POST", "/glasses-orders/{order_id}/steps"): SHOP, ("GET", "/frames"): SHOP,
    ("POST", "/glasses-orders/{order_id}/price"): SHOP, ("POST", "/glasses-orders/{order_id}/payments"): SHOP, ("GET", "/clinic/glasses-prices"): SHOP, ("PUT", "/clinic/glasses-prices"): {"admin"},      # test_glasses_checkout
    ("POST", "/frames/receive"): SHOP, ("POST", "/frames/{frame_id}/count"): SHOP, ("POST", "/frames/{frame_id}/correct"): SHOP,
    ("GET", "/patients/{patient_id}/history"): CLIN, ("POST", "/outside-records/{document_id}/review"): {"provider", "technician"}, ("POST", "/patients/{patient_id}/history"): CLIN, ("POST", "/tablet-checkins/{checkin_id}/review"): CLIN,
    ("GET", "/surveys"): DESK, ("POST", "/surveys/{survey_id}/over"): DESK, ("POST", "/surveys/{survey_id}/doctors"): DESK, ("PUT", "/patients/{patient_id}/offers"): DESK,      # the question after a visit, notices: test_feedback
    ("GET", "/clinic/surveys"): {"admin"}, ("PUT", "/clinic/surveys"): {"admin"}, ("GET", "/reports/feedback"): {"admin"}, ("GET", "/notices"): {"admin"}, ("GET", "/notices/reach"): {"admin"}, ("POST", "/notices"): {"admin"}, ("POST", "/notices/{notice_id}/stop"): {"admin"},
    ("GET", "/clinic/portal"): FRONT, ("PUT", "/clinic/portal"): {"admin"}, ("GET", "/patients/{patient_id}/portal"): FRONT, ("POST", "/patients/{patient_id}/portal"): FRONT,      # the patient's own page: test_portal
    ("GET", "/clinic/online-booking"): FRONT, ("PUT", "/clinic/online-booking"): {"admin"}, ("GET", "/appointments/online"): FRONT,      # patients book for themselves: test_online_booking
    ("GET", "/messages"): DESK | {"biller"}, ("GET", "/patients/{patient_id}/messages"): FRONT | {"biller"}, ("POST", "/patients/{patient_id}/messages"): FRONT | {"biller"},      # what patients write from home: test_portal_messages
    ("POST", "/patients/{patient_id}/messages/over"): FRONT | {"biller"}, ("POST", "/patients/{patient_id}/messages/{message_id}/take-back"): FRONT | {"biller"},
    ("POST", "/patients/{patient_id}/portal/end"): FRONT, ("POST", "/patients/{patient_id}/portal/release"): {"provider"}, ("POST", "/patients/{patient_id}/portal/hide"): {"provider"},
    ("GET", "/statements"): {"frontdesk", "biller", "admin"},       # bills and receipts on paper: test_statements
    ("POST", "/statements"): {"frontdesk", "biller", "admin"},
    ("GET", "/patients/{patient_id}/statement"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/statement"): {"frontdesk", "biller", "admin"},
    ("GET", "/payments/{payment_id}/receipt"): {"frontdesk", "biller", "admin"},
    ("POST", "/encounters/{encounter_id}/glasses"): {"provider"},    # a correction, only by who signed: test_glasses
    ("GET", "/calls"): FRONT,                                        # a patient's phone call: test_calls
    ("POST", "/patients/{patient_id}/calls"): FRONT - {"provider"},
    ("POST", "/patients/{patient_id}/calls/check"): FRONT - {"provider"},
    ("POST", "/calls/{call_id}/answer"): {"provider"},
    ("POST", "/calls/{call_id}/refills/{med_id}/take-back"): {"provider"},
    ("POST", "/calls/{call_id}/mistake"): FRONT,
    ("POST", "/bring-over/look"): {"admin"},                         # patients of an old system: test_bring_over
    ("POST", "/bring-over"): {"admin"},
    ("GET", "/bring-over"): {"admin"},
    ("POST", "/bring-over/{bring_id}/take-back"): {"admin"},
    ("GET", "/clinic/details"): FRONT | {"biller"},
    ("PATCH", "/clinic/details"): {"admin"},
    ("GET", "/clinic/hours"): FRONT,                                # opening hours, closed days: test_hours
    ("PUT", "/clinic/hours"): {"admin"},
    ("POST", "/clinic/closures"): {"admin"},
    ("POST", "/clinic/closures/{closure_id}/remove"): {"admin"},
    ("GET", "/appointments/to-move"): FRONT,
    ("POST", "/appointments/{appointment_id}/keep"): FRONT,
    ("GET", "/appointments/week"): FRONT,
    ("GET", "/waiting"): FRONT,
    ("POST", "/appointments/{appointment_id}/sooner"): FRONT,
    ("POST", "/freed-times/{freed_id}/give"): FRONT,
    ("POST", "/freed-times/{freed_id}/no"): FRONT,
    ("POST", "/treatments/{treatment_id}/remove"): CLIN,             # one of a signed note: provider only
    ("POST", "/encounters"): CLIN,
    ("POST", "/encounters/{encounter_id}/intake-done"): {"technician", "provider"},
    ("GET", "/encounters"): CLIN,
    ("GET", "/encounters/unsigned"): {"provider"},
    ("GET", "/encounters/{encounter_id}"): CLIN,
    ("PUT", "/encounters/{encounter_id}/findings"): {"provider", "technician"},
    ("POST", "/encounters/{encounter_id}/machine-file"): {"provider", "technician"},   # the pressure machine's file: test_machine_files
    ("POST", "/encounters/{encounter_id}/urgent-check"): {"provider", "technician"},   # both tested in test_urgent
    ("POST", "/encounters/{encounter_id}/urgent-noted"): {"provider"},
    ("POST", "/encounters/{encounter_id}/process"): {"provider"},
    ("POST", "/encounters/{encounter_id}/add-words"): {"provider"},        # tested in test_additions
    ("POST", "/encounters/{encounter_id}/check-meds"): {"provider"},
    ("POST", "/encounters/{encounter_id}/fact"): {"provider"},             # tested in test_told_facts
    ("POST", "/encounters/{encounter_id}/told"): {"provider"},             # tested in test_told
    ("POST", "/encounters/{encounter_id}/whose"): {"provider"},            # these three: tested in test_wrong_chart
    ("POST", "/encounters/{encounter_id}/move-words"): {"provider"},
    ("POST", "/encounters/{encounter_id}/move"): {"provider"},
    ("GET", "/usual-choices"): {"provider"},                                # tested in test_usual
    ("GET", "/own-plans"): {"provider"},                                    # these six: tested in test_own_plans
    ("POST", "/own-plans"): {"provider"},
    ("POST", "/own-plans/{plan_id}/rename"): {"provider"},
    ("POST", "/own-plans/{plan_id}/remove"): {"provider"},
    ("POST", "/encounters/{encounter_id}/keep-plan"): {"provider"},
    ("POST", "/encounters/{encounter_id}/use-plan"): {"provider"},
    ("POST", "/encounters/{encounter_id}/correct"): {"provider"},          # tested in test_corrections
    ("POST", "/diagnosis-codes"): {"provider"},                             # these two: test_diagnosis_search
    ("GET", "/billing-codes"): {"provider"},
    ("POST", "/encounters/{encounter_id}/medication-list"): {"provider"},
    ("GET", "/encounters/{encounter_id}/recap"): {"provider"},           # tested in test_recap
    ("POST", "/encounters/{encounter_id}/listen"): {"provider"},           # tested in test_listen
    ("POST", "/encounters/{encounter_id}/said-meds"): {"provider"},        # tested in test_told_meds
    ("GET", "/encounters/{encounter_id}/over-time"): {"provider"},         # tested in test_over_time
    ("POST", "/encounters/{encounter_id}/look-up"): {"provider"},          # tested in test_look_up
    ("GET", "/encounters/{encounter_id}/physician-draft"): {"provider"},   # tested in test_physician_drafts
    ("PUT", "/encounters/{encounter_id}/physician-draft"): {"provider"},
    ("GET", "/encounters/{encounter_id}/spoken-words"): {"provider"},   # tested in test_spoken_words
    ("PUT", "/encounters/{encounter_id}/spoken-words"): {"provider"},
    ("POST", "/encounters/{encounter_id}/next-time"): {"provider"},   # both: tested in test_next_time
    ("POST", "/next-time/{next_id}"): CLIN,
    ("GET", "/encounters/{encounter_id}/assistant-kept"): {"provider"},   # these five: tested in test_assistant_kept
    ("PUT", "/encounters/{encounter_id}/assistant-kept"): {"provider"},
    ("GET", "/patients/{patient_id}/ask"): {"provider"},
    ("POST", "/patients/{patient_id}/look-up"): {"provider"},
    ("GET", "/patients/{patient_id}/over-time"): {"provider"},
    ("POST", "/encounters/{encounter_id}/sign"): {"provider"},
    ("POST", "/encounters/{encounter_id}/cancel"): {"provider"},   # tested in test_cancelled_visits
    ("POST", "/encounters/{encounter_id}/amend"): {"provider"},
    ("GET", "/tasks"): ALL,                       # own queue only: tested in test_rbac
    ("POST", "/tasks"): ALL,                      # a colleague is asked something: test_told_colleague
    ("POST", "/tasks/{task_id}/done"): ALL,       # own queue only: tested in test_rbac
    ("POST", "/claims/{claim_id}/approve"): {"biller", "admin"},
    ("GET", "/reports/metrics"): {"admin"},
    ("GET", "/reports/owner"): {"admin"},
    ("GET", "/reports/owner/rows"): {"admin"},
    ("GET", "/reports/quality"): {"admin"},
    ("GET", "/reports/quality/rows"): {"admin"},
    ("GET", "/audit"): {"admin"},
    ("GET", "/claims"): {"biller", "admin", "provider"},
    ("GET", "/claims/count"): {"biller", "admin"},
    ("POST", "/patients/{patient_id}/eligibility"): FRONT | {"biller"},
    ("POST", "/appointments"): FRONT,
    ("GET", "/appointments"): FRONT,
    ("POST", "/appointments/{appointment_id}/check-in"): FRONT,
    ("POST", "/appointments/{appointment_id}/status"): FRONT,
    ("POST", "/appointments/{appointment_id}/move"): FRONT,
    ("POST", "/patients/{patient_id}/prior-auths"): {"provider", "biller", "admin"},
    ("GET", "/desk/done"): {"frontdesk", "admin"}, ("GET", "/desk/insurance"): {"frontdesk", "admin"},      # the front desk agent, all six: test_desk
    ("POST", "/desk/insurance/{appointment_id}/known"): {"frontdesk", "admin"}, ("POST", "/desk/actions/{action_id}/undo"): {"frontdesk", "admin"},
    ("GET", "/billing/done"): {"biller", "admin"}, ("PUT", "/billing/agent"): {"admin"},      # the billing agent: test_bill_agent
    ("PUT", "/desk/agent"): {"admin"}, ("GET", "/encounters/{encounter_id}/checkout"): {"frontdesk", "admin"},
    ("GET", "/stock"): {"technician", "provider", "admin", "biller"},
    ("GET", "/stock/given"): {"technician", "provider", "admin", "biller"},
    ("GET", "/stock/open"): CLIN,
    ("POST", "/stock/receive"): CLIN,
    ("POST", "/stock/{lot_id}/count"): CLIN,
    ("POST", "/stock/{lot_id}/correct"): CLIN,
    ("POST", "/stock/{lot_id}/send"): CLIN,
    ("GET", "/clinic/offices"): ALL, ("POST", "/clinic/offices"): {"admin"}, ("PATCH", "/clinic/offices/{office_id}"): {"admin"}, ("PUT", "/clinic/offices/{office_id}/hours"): {"admin"},      # several offices: test_offices
    ("PUT", "/clinic/offices/plan/{provider_id}"): {"admin"}, ("POST", "/encounters/{encounter_id}/office"): {"frontdesk", "technician", "provider", "admin"}, ("POST", "/clinic/offices/{office_id}/close"): {"admin"},
    ("POST", "/encounters/{encounter_id}/draws"): CLIN,
    ("POST", "/draws/{draw_id}/end"): CLIN,
    ("POST", "/treatments/{treatment_id}/box"): CLIN,
    ("GET", "/approvals"): {"frontdesk", "biller", "admin"},
    ("GET", "/patients/{patient_id}/approvals"): ALL,
    ("POST", "/patients/{patient_id}/approvals"): ALL,
    ("POST", "/patients/{patient_id}/approvals/ask"): {"frontdesk", "biller", "admin", "provider"},
    ("POST", "/approvals/{auth_id}/asked"): {"frontdesk", "biller", "admin"},
    ("POST", "/approvals/{auth_id}/not-needed"): {"frontdesk", "biller", "admin"},
    ("POST", "/approvals/{auth_id}/remove"): ALL,
    ("GET", "/patients/{patient_id}/lens-plan"): {"provider", "technician"},
    ("GET", "/patients/{patient_id}/surgeries"): {"provider", "technician", "frontdesk", "biller", "admin"},
    ("GET", "/surgeries/open"): {"provider", "technician", "frontdesk", "admin"},
    ("GET", "/surgeries/my-text/{kind}"): {"provider"},
    ("POST", "/patients/{patient_id}/surgeries"): {"provider"},
    ("POST", "/surgeries/{surgery_id}/change"): {"provider", "technician", "frontdesk", "admin"},
    ("POST", "/surgeries/{surgery_id}/off"): {"provider", "technician", "frontdesk", "admin"},
    ("POST", "/surgeries/{surgery_id}/note"): {"provider"},
    ("POST", "/surgeries/{surgery_id}/take-back"): {"provider"},
    ("GET", "/surgeries/{surgery_id}/day"): {"provider", "technician"},
    ("POST", "/surgeries/{surgery_id}/day"): {"provider", "technician"},
    ("POST", "/surgeries/{surgery_id}/day/take-back"): {"provider", "technician"},
    ("GET", "/clinic/surgery-center"): {"provider", "technician", "frontdesk", "admin"},
    ("PUT", "/clinic/surgery-center"): {"admin"},
    ("POST", "/patients/{patient_id}/lens-plan"): {"provider"},
    ("POST", "/patients/{patient_id}/lens-check"): {"provider", "technician"},
    ("POST", "/encounters/{encounter_id}/prescriptions"): {"provider"},
    ("POST", "/encounters/{encounter_id}/imaging"): {"provider", "technician"},
    ("PUT", "/imaging/{study_id}"): {"provider"},
    ("POST", "/imaging/{study_id}/resolve-no-images"): {"provider"},
    ("GET", "/patients/{patient_id}/imaging"): CLIN,                 # Imaging Center (Phase 2A, app/imaging.py)
    ("POST", "/patients/{patient_id}/imaging"): {"provider", "technician"},
    ("GET", "/imaging/{study_id}"): CLIN,
    ("GET", "/imaging/unread"): {"provider"},
    ("GET", "/arrivals"): {"technician", "provider"},                       # these six: tested in test_machine_pictures
    ("GET", "/arrivals/likely"): {"technician", "provider"},
    ("GET", "/arrivals/aside"): {"technician", "provider"},
    ("POST", "/arrivals/file"): {"technician", "provider"},
    ("POST", "/arrivals/put-aside"): {"technician", "provider"},
    ("GET", "/arrivals/news"): {"technician", "provider", "admin"},
    ("GET", "/documents"): {"frontdesk", "admin"}, ("POST", "/documents"): {"frontdesk", "admin"}, ("GET", "/documents/aside"): {"frontdesk", "admin"},      # these seven: tested in test_documents
    ("GET", "/documents/{document_id}/pages/{n}"): {"frontdesk", "admin"}, ("GET", "/documents/{document_id}/fit"): {"frontdesk", "admin"},
    ("POST", "/documents/{document_id}/file"): {"frontdesk", "admin"}, ("POST", "/documents/{document_id}/aside"): {"frontdesk", "admin"},
    ("GET", "/ask-all"): {"provider"}, ("GET", "/get-ready"): {"provider"}, ("GET", "/missing-tests"): {"technician"},
    ("GET", "/encounters/{encounter_id}/missing-tests"): {"provider", "technician", "admin"},      # tested in test_missing_tests
    ("POST", "/assistant/read"): {"provider", "technician", "frontdesk", "biller", "admin"},   # tested in test_reader
    ("GET", "/assistant/about"): {"provider", "technician", "frontdesk", "biller", "admin"}, ("POST", "/assistant/chat"): {"provider", "technician", "frontdesk", "biller", "admin"},   # tested in test_converse
    ("POST", "/assistant/references"): {"provider", "technician", "frontdesk", "biller", "admin"}, ("POST", "/patients/{patient_id}/record"): {"provider", "technician", "frontdesk", "biller", "admin"},
    ("GET", "/encounters/{encounter_id}/scan-words"): {"provider"},  # dictated words offered as the read (app/scan_reads.py)
    ("GET", "/tasks/overlooked"): {"provider"},
    ("POST", "/imaging/{study_id}/instances"): {"provider", "technician"},
    ("POST", "/tasks/{task_id}/report"): {"frontdesk", "technician", "admin"},     # what came back for a referral or an order
    ("POST", "/imaging/instances/{instance_id}/links"): CLIN,
    ("POST", "/imaging/instances/{instance_id}/remove"): {"provider", "admin"},
    ("GET", "/imaging/storage/cleanup"): {"admin"},                  # storage deletion queue (PR 72 review)
    ("POST", "/imaging/storage/cleanup/retry"): {"admin"},
    ("GET", "/recalls"): FRONT,
    ("POST", "/recalls/{recall_id}/schedule"): FRONT,
    ("POST", "/recalls/{recall_id}/close"): FRONT,
    ("POST", "/claims/{claim_id}/remit"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/resubmit"): {"biller", "admin"},
    ("GET", "/claims/{claim_id}"): {"biller", "admin", "provider"},   # corrections (app/claims.py): test_claim_corrections
    ("POST", "/claims/{claim_id}/correct"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/answer"): {"provider"},
    ("POST", "/claims/{claim_id}/still-waiting"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/close"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/void"): {"biller", "admin"},
    ("GET", "/second-claims"): {"biller", "admin"},                  # these five: test_second_insurer
    ("POST", "/claims/{claim_id}/second"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/send"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/remit"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/close"): {"biller", "admin"},
    ("GET", "/balances"): {"frontdesk", "biller", "admin"},          # tested in test_patient_payments
    ("POST", "/patients/{patient_id}/estimate/look"): {"frontdesk", "biller", "admin"},      # these seven: test_estimates_plans
    ("POST", "/patients/{patient_id}/estimates"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/payment-plans"): {"frontdesk", "biller", "admin"},
    ("GET", "/payment-plans/late"): {"frontdesk", "biller", "admin"},
    ("GET", "/payment-plans/{payplan_id}/paper"): {"frontdesk", "biller", "admin"},
    ("POST", "/payment-plans/{payplan_id}/spoke"): {"frontdesk", "biller", "admin"},
    ("POST", "/payment-plans/{payplan_id}/end"): {"frontdesk", "biller", "admin"},
    ("GET", "/patients/{patient_id}/access"): {"admin"},
    ("GET", "/patients/{patient_id}/account"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/payments"): {"frontdesk", "biller", "admin"},
    ("POST", "/payments/{payment_id}/void"): {"frontdesk", "biller", "admin", "technician"},      # a technician only one for glasses: test_glasses_checkout
    ("POST", "/patients/{patient_id}/write-offs"): {"biller", "admin"},      # these four: test_writeoffs_self_pay
    ("POST", "/claims/{claim_id}/bill-patient"): {"biller", "admin"},
    ("GET", "/clinic/billing-rules"): {"frontdesk", "biller", "admin"},
    ("PUT", "/clinic/billing-rules"): {"admin"},
    ("GET", "/clinic/prices"): {"biller", "admin"},   # app/charges.py: test_clean_claims
    ("PUT", "/clinic/prices"): {"admin"},
    ("POST", "/claims/{claim_id}/drug"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/exam-separate"): {"biller", "admin"},
    ("GET", "/users"): {"admin"},                                 # these four: tested in test_staff
    ("POST", "/users"): {"admin"},
    ("PATCH", "/users/{user_id}"): {"admin"},
    ("POST", "/users/{user_id}/reset"): {"admin"},
    ("POST", "/users/{user_id}/unlock"): {"admin"},
    ("POST", "/users/{user_id}/disabled"): {"admin"},
    ("POST", "/users/{user_id}/role"): {"admin"},                 # own clinic, never oneself: tested in test_roles
    ("GET", "/auth/me"): ALL,
    ("POST", "/auth/password"): ALL,                              # one's own: these two tested in test_staff
    ("POST", "/auth/confirm"): ALL,
    ("GET", "/auth/sessions"): ALL,                               # own sessions only: tested in test_sessions
    ("POST", "/auth/sessions/{session_id}/revoke"): ALL,          # own sessions only: tested in test_sessions
}
PUBLIC = {("POST", "/auth/login"), ("POST", "/auth/setup")}          # setup: needs a one-time code, tested in test_staff
# Session routes outside the role loop (calling them would end the shared test sessions); tested in test_sessions:
# refresh and logout take the refresh cookie (no role), logout-all any signed-in user.
SESSION = {("POST", "/auth/refresh"), ("POST", "/auth/logout"), ("POST", "/auth/logout-all")}
PENDING = {("POST", "/auth/mfa/enroll"), ("POST", "/auth/mfa/verify"), ("POST", "/auth/setup/finish")}
# Image bytes: no bearer token (an <img> cannot send one); the signed link itself is checked. Tested in test_imaging.
LINK = {("GET", "/imaging/content/{token}")}
# An eye machine's own key, no person's sign-in. Tested in test_machine_pictures.
MACHINE = {("POST", "/machine/fax"), ("POST", "/machine/pictures"), ("GET", "/machine/worklist")}
# The tablet in a patient's hand: a code and the birthday, nobody's sign-in. Tested in test_tablet and test_consents.
FEEDBACK = {("POST", "/feedback/open"), ("POST", "/feedback/send")}      # nobody is signed in: the key of one link, for one answer (test_feedback)
TABLET = {("POST", "/tablet/start"), ("POST", "/tablet/open"), ("PUT", "/tablet/answers"), ("POST", "/tablet/done"), ("POST", "/tablet/sign"), ("POST", "/tablet/question"), ("POST", "/tablet/here")}
# The patient's own page from home: a code, the birthday and a cookie of its own, nobody's sign-in. Tested in test_portal, also that its key opens none of the staff's routes.
PORTAL = {("POST", "/portal/ask"), ("POST", "/portal/enter"), ("POST", "/portal/leave"), ("GET", "/portal/me"), ("GET", "/portal/summaries/{encounter_id}"), ("GET", "/portal/images/{instance_id}"),
          ("GET", "/portal/messages"), ("POST", "/portal/messages"), ("POST", "/portal/messages/eye"), ("POST", "/portal/messages/read"), ("GET", "/portal/bill"), ("POST", "/portal/form"), ("PUT", "/portal/form"), ("POST", "/portal/form/send"),
          ("GET", "/portal/booking"), ("GET", "/portal/times"), ("POST", "/portal/book"), ("POST", "/portal/book/worse"), ("POST", "/portal/visits/{appointment_id}/move"), ("POST", "/portal/visits/{appointment_id}/cancel")}


def routes():
    out = set()
    for r in main.app.routes:
        if hasattr(r, "methods") and not r.path.startswith(("/docs", "/redoc", "/openapi")):
            out |= {(m, r.path) for m in r.methods if m != "HEAD"}
    return out


def url(path):
    """Fill every path id with a random UUID: the role check must answer before any lookup."""
    return path.format(**{k: uuid.uuid4() for k in
                          ("patient_id", "document_id", "n", "surgery_id", "kind", "action_id", "allergy_id", "med_id", "encounter_id", "task_id", "claim_id", "appointment_id",
                           "study_id", "recall_id", "problem_id", "user_id", "session_id", "instance_id", "payment_id", "treatment_id", "letter_id", "paper_id", "other", "join_id", "call_id", "closure_id", "second_id", "copy_id", "bring_id", "plan_id", "payplan_id", "number", "next_id", "auth_id", "checkin_id", "lot_id", "draw_id", "consent_id", "form", "freed_id", "text_id", "message_id", "order_id", "frame_id", "survey_id", "notice_id", "office_id", "provider_id")})


@pytest.fixture(scope="module")
def heads(env):
    c = env["client"]
    return {f"{r}@{clinic}": login(c, f"{r}@{clinic}.example") for r in ROLES for clinic in ("demo", "other")}


def test_policy_covers_every_route():
    assert routes() == set(POLICY) | PUBLIC | PENDING | SESSION | LINK | MACHINE | TABLET | PORTAL | FEEDBACK


def test_every_route_every_role(env, heads):
    c = env["client"]
    for (method, path), allowed in POLICY.items():
        u = url(path)
        assert c.request(method, u, json={}).status_code == 401, (method, path)                 # no token
        for role in ROLES:
            r = c.request(method, u, headers=heads[f"{role}@demo"], json={})
            assert (r.status_code == 403) == (role not in allowed), (method, path, role, r.status_code, r.text)


def test_password_alone_reaches_nothing(env):
    """A token from the password step (MFA not done) opens only the MFA routes."""
    c = env["client"]
    r = c.post("/auth/login", json={"email": "admin@demo.example", "password": __import__("app.seed").seed.DEMO_PASSWORD})
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    for method, path in POLICY:
        assert c.request(method, url(path), headers=pending, json={}).status_code == 401, (method, path)


@pytest.fixture(scope="module")
def other(env, heads):
    """The other clinic's records: one signed visit (claim, tasks, recall, Rx, imaging), one open visit,
    an appointment, a chart medication."""
    import app.worker as w
    w_redis, w.redis_client = w.redis_client, lambda: FakeRedis()
    c, h = env["client"], {r: heads[f"{r}@other"] for r in ROLES}
    pid = c.post("/patients/search", headers=h["provider"], json={"q": "Dummyson"}).json()[0]["patient_id"]
    med = c.post(f"/patients/{pid}/medications", headers=h["frontdesk"], json={"name": "artificial tears"}).json()
    allergy = c.post(f"/patients/{pid}/allergies", headers=h["frontdesk"], json={"substance": "latex"}).json()
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    study = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    closure = c.post("/clinic/closures", headers=h["admin"], json=[{"from_day": "2099-12-25"}]).json()["closures"][0]
    photo_study = c.post(f"/patients/{pid}/imaging", headers=h["technician"],
                         json={"kind": "fundus_photo", "eye": "OD"}).json()
    img = c.post(f"/imaging/{photo_study['study_id']}/instances?eye=OD", headers={**h["technician"],
                 "Content-Type": "image/png"}, content=PNG).json()["instances"][0]
    rx = c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"],
                json={"kind": "contacts", "od": {"sph": -1.0, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.0, "bc": 8.6, "dia": 14.2}}).json()
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year, letter to primary care. Work note for two days. Order visual field OU."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    s = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert s.status_code == 200, s.text
    payment = c.post(f"/patients/{pid}/payments", headers=h["biller"],
                     json={"payment_id": str(uuid.uuid4()), "amount": 5, "method": "cash"}).json()
    open_eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    appt = c.post("/appointments", headers=h["provider"], json={
        "patient_id": pid, "starts_at": (dt.datetime.now() + dt.timedelta(days=1)).isoformat()}).json()
    next_id = c.post(f"/encounters/{open_eid}/next-time", headers=h["provider"], json={"next_id": str(uuid.uuid4()), "words": "check the angle"}).json()["next_time"][0]["next_id"]
    lot = c.post("/stock/receive", headers=h["technician"], json={"product": "aflibercept (Eylea)", "lot": "THEIRS1", "expires_on": str(dt.date.today() + dt.timedelta(days=200)), "count": 3, "source": "bought"}).json()
    draw = c.post(f"/encounters/{open_eid}/draws", headers=h["technician"], json={"lot_id": lot["lot_id"], "eye": "OD"}).json()
    paper = c.post("/documents", headers={**h["frontdesk"], "Content-Type": "application/pdf"}, content=paper_maker.pdf(f"Patient: Gia Samplewood\n{uuid.uuid4()}")).json()["document_id"]
    recall = c.get("/recalls", headers=h["frontdesk"]).json()[0]
    task = c.get("/tasks", headers=h["technician"]).json()[0]
    w.redis_client = w_redis
    problem = c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Asthma"}).json()
    treatment = c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-03-01"}).json()[0]
    twice = [c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Twice", "last_name": "Registered", "dob": "1950-01-01"}).json()["patient_id"] for _ in range(2)]
    shown = c.get(f"/patients/{twice[0]}/join/{twice[1]}", headers=h["frontdesk"]).json()["shown"]
    join = c.post(f"/patients/{twice[0]}/join", headers=h["frontdesk"], json={"other": twice[1], "reason": "registered twice", "shown": shown}).json()
    with psycopg.connect(env["owner"]) as conn:
        second = str(conn.execute("INSERT INTO second_claims (clinic_id, encounter_id, claim_id, payer_id, status) SELECT clinic_id, encounter_id, claim_id, 'PLAN-B', 'review' FROM billing_claims WHERE claim_id = %s RETURNING second_id",
                                  (s.json()["claim"]["claim_id"],)).fetchone()[0])
        approval = str(conn.execute("INSERT INTO prior_auths (clinic_id, patient_id, drug, eye, status, auth_number, valid_from, valid_until) SELECT clinic_id, patient_id, 'Eylea', 'OD', 'approved', 'PA-THEIRS', current_date - 90, current_date + 5 "
                                    "FROM patients WHERE patient_id = %s RETURNING auth_id", (pid,)).fetchone()[0])
        payplan = str(conn.execute("INSERT INTO payment_plans (clinic_id, patient_id, total, monthly, first_on, visits, agreed_by) SELECT e.clinic_id, e.patient_id, 40, 10, current_date - 40, array[e.encounter_id], e.provider_id FROM encounters e "
                                   "WHERE e.encounter_id = %s RETURNING plan_id", (open_eid,)).fetchone()[0])
        action = str(conn.execute("INSERT INTO desk_actions (clinic_id, patient_id, appointment_id, kind, result) SELECT clinic_id, patient_id, appointment_id, 'missed', 'no-show' FROM appointments "
                                  "WHERE appointment_id = %s RETURNING action_id", (appt["appointment_id"],)).fetchone()[0])
        checkin = str(conn.execute("INSERT INTO tablet_checkins (clinic_id, patient_id, encounter_id, code_hash, answers, done_at) SELECT clinic_id, patient_id, encounter_id, 'x', '{\"contact\": {\"phone\": \"555-0199\"}}', now() FROM encounters "
                                   "WHERE encounter_id = %s RETURNING checkin_id", (open_eid,)).fetchone()[0])
        consent = str(conn.execute("INSERT INTO consents (clinic_id, patient_id, encounter_id, form, eye, title, sheet, statement, example, doctor, asked_by) SELECT clinic_id, patient_id, encounter_id, 'slt', 'OD', 'SLT', 'x', 'x', true, 'x', provider_id FROM encounters "
                                   "WHERE encounter_id = %s RETURNING consent_id", (open_eid,)).fetchone()[0])
        text = str(conn.execute("INSERT INTO patient_texts (clinic_id, patient_id, way, phone, body, state, appointment_id, starts_at, read_as, result) SELECT clinic_id, patient_id, 'in', '2145550123', 'x', 'open', appointment_id, starts_at, 'other', 'desk' "
                                "FROM appointments WHERE appointment_id = %s RETURNING text_id", (appt["appointment_id"],)).fetchone()[0])
        frame = str(conn.execute("INSERT INTO frames (clinic_id, brand, model, added_by) SELECT clinic_id, 'Theirs', 'X1', provider_id FROM encounters WHERE encounter_id = %s RETURNING frame_id", (open_eid,)).fetchone()[0])
        conn.execute("SELECT set_config('app.user_id', provider_id::text, true) FROM encounters WHERE encounter_id = %s", (open_eid,))
        made_from = conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by) SELECT clinic_id, encounter_id, 'glasses', '{\"sph\": -1}', '{\"sph\": -1}', current_date + 300, provider_id FROM encounters WHERE encounter_id = %s RETURNING rx_id", (open_eid,)).fetchone()[0]
        order = str(conn.execute("INSERT INTO glasses_orders (clinic_id, number, encounter_id, rx_id, od, os, use, material, pd_od, pd_os, frame_id, due, ordered_by) SELECT clinic_id, 1001, encounter_id, %s, '{\"sph\": -1}', '{\"sph\": -1}', 'distance', 'trivex', 31, 31, %s, current_date - 2, provider_id "
                                 "FROM encounters WHERE encounter_id = %s RETURNING order_id", (made_from, frame, open_eid)).fetchone()[0])
        conn.execute("INSERT INTO glasses_order_steps (clinic_id, order_id, n, kind, due, done_by) SELECT clinic_id, order_id, 1, 'lab', due, ordered_by FROM glasses_orders WHERE order_id = %s", (order,))
        conn.execute("UPDATE clinics SET glasses_shop = true")
        office = str(conn.execute("INSERT INTO offices (clinic_id, name) SELECT clinic_id, 'Their office' FROM encounters WHERE encounter_id = %s RETURNING office_id", (open_eid,)).fetchone()[0])
        survey = str(conn.execute("INSERT INTO patient_surveys (clinic_id, patient_id, encounter_id, phone, key_hash, open_until, answered_at, answers, rating, waits) SELECT clinic_id, patient_id, encounter_id, '2145550123', sha256('x'), now() + interval '9 days', now(), 1, 1, true "
                                  "FROM encounters WHERE encounter_id = %s RETURNING survey_id", (open_eid,)).fetchone()[0])
        notice = str(conn.execute("INSERT INTO notices (notice_id, clinic_id, kind, who, words, planned, made_by) SELECT gen_random_uuid(), clinic_id, 'news', 'seen', 'We are closed.', 3, provider_id FROM encounters WHERE encounter_id = %s RETURNING notice_id", (open_eid,)).fetchone()[0])
        message = str(conn.execute("INSERT INTO portal_messages (message_id, clinic_id, patient_id, words) SELECT gen_random_uuid(), clinic_id, patient_id, 'a question' FROM appointments WHERE appointment_id = %s RETURNING message_id",
                                   (appt["appointment_id"],)).fetchone()[0])
        freed = str(conn.execute("INSERT INTO freed_times (clinic_id, provider_id, starts_at) SELECT clinic_id, provider_id, now() + interval '20 days' FROM appointments WHERE appointment_id = %s RETURNING freed_id",
                                 (appt["appointment_id"],)).fetchone()[0])
    old = {"files": [{"name": "p.csv", "data": base64.b64encode(b"First Name,Last Name,DOB\nBrought,Over,1951-02-03\n").decode()}]}
    brought = c.post("/bring-over", headers=h["admin"], json={**old, "state": c.post("/bring-over/look", headers=h["admin"], json=old).json()["state"]}).json()
    c.post(f"/patients/{pid}/surgeries", headers=h["provider"], json={"kind": "cataract", "eye": "OS"})
    surgery = c.get(f"/patients/{pid}/surgeries", headers=h["provider"]).json()["operations"][0]["surgery_id"]
    return {"office_id": office, "provider_id": owner_user(env, "provider@other.example"), "survey_id": survey, "notice_id": notice, "order_id": order, "frame_id": frame, "message_id": message, "text_id": text, "document_id": paper, "n": 1, "payplan_id": payplan, "surgery_id": surgery, "kind": "cataract", "form": "no such form", "freed_id": freed, "consent_id": consent, "lot_id": lot["lot_id"], "draw_id": draw["draw_id"], "checkin_id": checkin, "action_id": action, "bring_id": brought["bring_id"], "second_id": second, "auth_id": approval, "patient_id": pid, "allergy_id": allergy["allergy_id"], "problem_id": problem["problem_id"], "med_id": med["med_id"], "encounter_id": eid, "open": open_eid,
            "study_id": study["study_id"], "rx": rx["rx_id"], "claim_id": s.json()["claim"]["claim_id"],
            "appointment_id": appt["appointment_id"], "recall_id": recall["recall_id"], "task_id": task["task_id"],
            "clinic": s.json()["claim"]["clinic_id"], "user_id": owner_user(env, "provider@other.example"),
            "session_id": jwt_claims(h["provider"])["sid"], "instance_id": img["instance_id"],
            "payment_id": payment["payment_id"], "closure_id": closure["closure_id"], "other": twice[0], "join_id": join["join_id"], "treatment_id": treatment["treatment_id"],
            "letter_id": c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"][0]["letter_id"],
            "paper_id": c.get(f"/encounters/{eid}", headers=h["provider"]).json()["papers"][0]["paper_id"],
            "call_id": c.post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "eye pain"}).json()["call_id"],
            "next_id": next_id, "number": "none",      # a save number is looked for among one's own saves only (test_saves)
            "plan_id": c.post("/own-plans", headers=h["provider"], json={"encounter_id": open_eid, "name": "theirs", "rows": [{"list": "plan", "text": "Lid scrubs."}]}).json()["plan_id"],
            "copy_id": c.post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "paper"}).text[-39:-3]}


def jwt_claims(heads):
    """The claims of a test access token (signature checked)."""
    from app import auth
    return auth.decode(heads["Authorization"].split()[1])


def owner_user(env, email):
    with psycopg.connect(env["owner"]) as conn:
        return str(conn.execute("SELECT user_id FROM users WHERE email = %s", (email,)).fetchone()[0])


def snapshot(owner_url, clinic):
    """Every row of one clinic, in every table but the audit log, as text: to prove nothing changed."""
    with psycopg.connect(owner_url) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = "
            "'clinic_id' AND table_name NOT IN ('audit_logs') ORDER BY 1")]
        return {t: conn.execute(f"SELECT coalesce(string_agg(to_jsonb(x)::text, '|' ORDER BY to_jsonb(x)::text), '') "
                                f"FROM {t} x WHERE clinic_id = %s", (clinic,)).fetchone()[0] for t in tables}


def test_other_clinic_ids_get_nothing_anywhere(env, heads, other):
    """Every route that takes an id, called by every allowed role of the demo clinic with the other clinic's ids and
    a valid body: never 2xx, never their data in the answer, and nothing of theirs changes."""
    c = env["client"]
    when = (dt.datetime.now() + dt.timedelta(days=2)).isoformat()
    bodies = {
        ("PATCH", "/patients/{patient_id}"): {"phone": "555-0100"},
        ("POST", "/patients/{patient_id}/allergies"): {"substance": "sulfa"},
        ("POST", "/patients/{patient_id}/medications"): {"name": "timolol"},
        ("POST", "/patients/{patient_id}/asked"): {"list": "allergies", "shown": []},
        ("POST", "/patients/{patient_id}/problems"): {"description": "x"},
        ("POST", "/patients/{patient_id}/treatments"): {"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-01-02"},
        ("POST", "/treatments/{treatment_id}/fill"): {"drug": "faricimab"},
        ("POST", "/patients/{patient_id}/iop-target"): {"targets": {"OD": 18}, "was": {}},
        ("POST", "/treatments/{treatment_id}/remove"): {"reason": "entered in error"},
        ("POST", "/patients/{patient_id}/calls"): {"call_id": str(uuid.uuid4()), "said": "eye pain"},
        ("POST", "/patients/{patient_id}/calls/check"): {"said": "eye pain"},
        ("POST", "/calls/{call_id}/answer"): {"answer": "today"},
        ("POST", "/patients/{patient_id}/messages"): {"message_id": str(uuid.uuid4()), "words": "x"}, ("POST", "/patients/{patient_id}/messages/over"): {"seen": str(uuid.uuid4()), "how": "nothing"},
        ("POST", "/texts/{text_id}/over"): {"how": "dealt"}, ("POST", "/surveys/{survey_id}/over"): {"answers": 1}, ("POST", "/surveys/{survey_id}/doctors"): {"answers": 1}, ("PUT", "/patients/{patient_id}/offers"): {"on": True}, ("PUT", "/patients/{patient_id}/texts"): {"on": False}, ("POST", "/patients/{patient_id}/texts/answer"): {"said": "no"}, ("POST", "/appointments/{appointment_id}/confirm"): {"starts_at": when},
        ("POST", "/patients/{patient_id}/consents"): {"form": "slt", "eye": "OD"}, ("POST", "/consents/{consent_id}/end"): {"kind": "not needed"},
        ("POST", "/patients/{patient_id}/history"): {"after": None, "said": {"operations_none": True}},
        ("POST", "/outside-records/{document_id}/review"): {"keep": [], "state": "x"}, ("POST", "/tablet-checkins/{checkin_id}/review"): {"keep": [], "state": "x"}, ("POST", "/tablet-checkins/{checkin_id}/contact"): {"keep": ["phone"], "state": "x"},
        ("POST", "/calls/{call_id}/mistake"): {"reason": "wrong chart"},
        ("POST", "/next-time/{next_id}"): {"do": "done"},
        ("POST", "/letters/{letter_id}/sent"): {"how": "mailed", "to_name": "Dr. Lee", "to_contact": "1 Main St", "version": "x"},
        ("POST", "/papers/{paper_id}/told"): {"days": "visit only"},
        ("POST", "/papers/{paper_id}/given"): {"how": "mailed", "version": "x"},
        ("POST", "/encounters/{encounter_id}/summary/printed"): {"version": "x"},
        ("POST", "/patients/{patient_id}/record-copies"): {"form": "paper"},
        ("POST", "/bring-over/{bring_id}/take-back"): {"reason": "the wrong file"},
        ("POST", "/documents/{document_id}/file"): {"patient_id": other["patient_id"], "kind": "referral", "pages": [0]},
        ("POST", "/record-copies/{copy_id}/given"): {"to": "Rosa Marchetti"},
        ("POST", "/patients/{patient_id}/statement"): {"statement_id": str(uuid.uuid4()), "version": "x", "last": None},
        ("POST", "/encounters/{encounter_id}/glasses-orders"): {"rx_id": other["order_id"], "use": "distance", "material": "trivex", "pd_od": 31, "pd_os": 31, "frame_id": other["frame_id"], "due": str(dt.date.today() + dt.timedelta(days=5))},
        ("POST", "/glasses-orders/{order_id}/steps"): {"step": 1, "kind": "cancelled", "reason": "not theirs", "frame_back": True}, ("POST", "/glasses-orders/{order_id}/price"): {"step": 1, "typed": {"frame": 1, "distance": 1, "trivex": 1}, "pays": 3},
        ("POST", "/glasses-orders/{order_id}/payments"): {"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": 1, "method": "cash", "left": 1},
        ("POST", "/frames/{frame_id}/count"): {"left": 1, "shown": 2, "reason": "counted"}, ("POST", "/frames/{frame_id}/correct"): {"brand": "Not", "model": "Theirs", "shown": {"brand": "Not", "model": "Theirs"}},
        ("POST", "/encounters/{encounter_id}/contact-lenses"): {"was": None, "final": True, "reason": "x x x", "od": {"brand": "MyDay", "bc": "8.4", "dia": "14.2", "sph": "-2.00"}},
        ("POST", "/encounters/{encounter_id}/glasses"): {"withdrawn": True, "reason": "x x x", "was": None, "note_version": 1},
        ("PUT", "/encounters/{encounter_id}/findings"): {"iop_od": 12},
        ("POST", "/encounters/{encounter_id}/urgent-check"): {"iop_od": 12},
        ("POST", "/encounters/{encounter_id}/urgent-noted"): {"seen": ["pressure 58 right eye"]},
        ("POST", "/encounters/{encounter_id}/process"): {"transcript": "Lens OS clear."},
        ("POST", "/encounters/{encounter_id}/add-words"): {"transcript": "Lens OS clear.", "draft_version": 1, "working_revision": 1},
        ("PUT", "/encounters/{encounter_id}/spoken-words"): {"words": "x"},
        ("POST", "/encounters/{encounter_id}/next-time"): {"next_id": "00000000-0000-4000-8000-000000000059", "words": "check the angle"},
        ("PUT", "/encounters/{encounter_id}/assistant-kept"): {"kind": "seen", "item": "0123456789abcdef"},
        ("POST", "/patients/{patient_id}/look-up"): {"question": "timolol?"}, ("POST", "/patients/{patient_id}/record"): {"words": "timolol"},
        ("POST", "/encounters/{encounter_id}/check-meds"): {"medications": []},
        ("POST", "/encounters/{encounter_id}/fact"): {"words": "He is allergic to sulfa."},
        ("POST", "/encounters/{encounter_id}/said-meds"): {"transcript": "He takes tamsulosin."},
        ("POST", "/medications/{med_id}/use"): {"kind": "not using", "words": "it burned"},
        ("POST", "/encounters/{encounter_id}/told"): {"words": "Refer to retina."},
        ("POST", "/encounters/{encounter_id}/whose"): {"text": "This is Mrs. Garcia here for her check."},
        ("POST", "/encounters/{encounter_id}/move-words"): {"text": "This is Mrs. Garcia here for her check."},
        ("POST", "/encounters/{encounter_id}/move"): {"text": "Lens OS clear.", "to": "00000000-0000-4000-8000-000000000001"},
        ("POST", "/encounters/{encounter_id}/keep-plan"): {"plan_text": "Lid scrubs."},
        ("POST", "/encounters/{encounter_id}/use-plan"): {"plan_id": str(uuid.uuid4())},
        ("POST", "/own-plans"): {"encounter_id": str(uuid.uuid4()), "name": "lids", "rows": [{"list": "plan", "text": "Lid scrubs."}]},
        ("POST", "/own-plans/{plan_id}/rename"): {"name": "lids"},
        ("POST", "/encounters/{encounter_id}/correct"): {"words": "Cancel the OCT.", "note": {"findings": {}, "billing": {"visit_code": {"code": "99213", "description": "", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []}}},
        ("POST", "/encounters/{encounter_id}/medication-list"): {"medications": []},
        ("POST", "/encounters/{encounter_id}/look-up"): {"question": "timolol?"},
        ("PUT", "/encounters/{encounter_id}/physician-draft"): {
            "source_draft_version": 1, "expected_revision": 0, "request_id": "00000000-0000-4000-8000-000000000001",
            "content": {"findings": {"assessment_text": "x"}, "billing": {
                "visit_code": {"code": "92012", "description": "", "modifiers": []}, "procedures": [],
                "diagnostics": [], "icd10_codes": [], "ncci_flags": []}}},
        ("POST", "/encounters/{encounter_id}/cancel"): {"reason": "opened by mistake"},
        ("POST", "/encounters/{encounter_id}/amend"): {"text": "x"},
        ("POST", "/tasks/{task_id}/done"): {"resolution": "ok"},
        ("POST", "/appointments/{appointment_id}/status"): {"status": "cancelled"},
        ("POST", "/appointments/{appointment_id}/move"): {"starts_at": when},
        ("POST", "/appointments/{appointment_id}/keep"): {"keys": ["weekday"], "starts_at": "2030-01-05T09:00:00Z", "provider_id": str(uuid.uuid4())},
        ("POST", "/appointments/{appointment_id}/sooner"): {"sooner": ""},
        ("POST", "/freed-times/{freed_id}/give"): {"appointment_id": str(uuid.uuid4()), "starts_at": "2030-01-05T09:00:00Z"},
        ("POST", "/freed-times/{freed_id}/no"): {"appointment_id": str(uuid.uuid4()), "starts_at": "2030-01-05T09:00:00Z"},
        ("POST", "/patients/{patient_id}/prior-auths"): {"cpt_code": "67028"},
        ("POST", "/patients/{patient_id}/approvals"): {"drug": "Eylea", "eye": "OD", "auth_number": "PA-1", "valid_from": str(dt.date.today()), "valid_until": str(dt.date.today() + dt.timedelta(days=100))},
        ("POST", "/patients/{patient_id}/approvals/ask"): {"drug": "Eylea", "eye": "OD"},
        ("POST", "/stock/{lot_id}/count"): {"left": 1, "shown": 2, "reason": "counted"},
        ("POST", "/stock/{lot_id}/correct"): {"expires_on": str(dt.date.today()), "source": "sample"},
        ("POST", "/stock/{lot_id}/send"): {"office_id": str(uuid.uuid4()), "count": 1, "shown": 2},
        ("PATCH", "/clinic/offices/{office_id}"): {"name": "Ours"},
        ("POST", "/encounters/{encounter_id}/office"): {"office_id": str(uuid.uuid4()), "was": None},
        ("PUT", "/clinic/offices/{office_id}/hours"): {"hours": None, "was": None},
        ("PUT", "/clinic/offices/plan/{provider_id}"): {"days": None, "was": None},
        ("POST", "/encounters/{encounter_id}/draws"): {"lot_id": other["lot_id"], "eye": "OD"},
        ("POST", "/draws/{draw_id}/end"): {"how": "back"},
        ("POST", "/treatments/{treatment_id}/box"): {"lot_id": other["lot_id"]},
        ("POST", "/approvals/{auth_id}/remove"): {"reason": "entered in error"},
        ("POST", "/patients/{patient_id}/surgeries"): {"kind": "cataract", "eye": "OS"},
        ("POST", "/surgeries/{surgery_id}/change"): {"rev": 1, "place": "Here"},
        ("POST", "/surgeries/{surgery_id}/off"): {"rev": 1, "reason": "not wanted"},
        ("POST", "/surgeries/{surgery_id}/note"): {"rev": 1, "day": "2026-01-01", "diagnosis": "Cataract", "anesthesia": "topical", "no_implant": True, "description": "What was done, in enough words.", "no_complications": True},
        ("POST", "/surgeries/{surgery_id}/take-back"): {"rev": 1, "reason": "wrong eye"},
        ("POST", "/surgeries/{surgery_id}/day"): {"rev": 1, "part": "vitals", "at": "00:00", "pulse": 70},
        ("POST", "/surgeries/{surgery_id}/day/take-back"): {"rev": 1, "entry_id": str(uuid.uuid4()), "reason": "wrong eye"},
        ("POST", "/patients/{patient_id}/lens-plan"): {"eye": "OD", "was": None, "charts": "", "model": "SN60WF", "power": 21.5, "target": -0.25},
        ("POST", "/patients/{patient_id}/lens-check"): {"birthday": "1950-01-01", "eye": "OD", "model": "SN60WF", "power": 21.5},
        ("POST", "/encounters/{encounter_id}/prescriptions"): {"kind": "contacts", "od": {"sph": 0, "bc": 8.6, "dia": 14.2}, "os": {"sph": 0, "bc": 8.6, "dia": 14.2}},
        ("POST", "/encounters/{encounter_id}/imaging"): {"kind": "oct_macula", "eye": "OD"},
        ("PUT", "/imaging/{study_id}"): {"interpretation": "x", "image_revision": 0},
        ("POST", "/imaging/{study_id}/resolve-no-images"): {"reason": "no images left", "image_revision": 0},
        ("POST", "/patients/{patient_id}/imaging"): {"kind": "fundus_photo", "eye": "OD"},
        ("POST", "/imaging/instances/{instance_id}/remove"): {"reason": "entered in error"},
        ("POST", "/recalls/{recall_id}/schedule"): {"starts_at": when},
        ("POST", "/claims/{claim_id}/still-waiting"): {"note": "in process", "check_on": str(dt.date.today() + dt.timedelta(days=5))},
        ("POST", "/claims/{claim_id}/close"): {"reason": "denial is right"},
        ("POST", "/second-claims/{second_id}/close"): {"reason": "not covered"},
        ("POST", "/claims/{claim_id}/drug"): {"drug": ["00000000-0000-4000-8000-000000000001"], "not_billed": "a sample"},
        ("POST", "/claims/{claim_id}/void"): {"reason": "wrong patient"},
        ("POST", "/claims/{claim_id}/answer"): {"supported": True, "codes": ["67028-RT"], "text": "yes"},
        ("POST", "/claims/{claim_id}/correct"): {"reason": "wrong code", "icd10_codes": [{"code": "H25.12", "description": "", "eye": "OS"}],
                                                 "cpt_codes": [{"code": "92012", "description": "", "modifiers": []}]},
        ("POST", "/patients/{patient_id}/correct"): {**{"first_name": "Any", "last_name": "Body", "dob": "1960-01-01", "sex": "U"}, "was": {"first_name": "Any", "last_name": "Body", "dob": "1960-01-01", "sex": "U"}, "reason": "misspelled"},
        ("POST", "/patients/{patient_id}/apart"): {"other": "00000000-0000-4000-8000-000000000006"},
        ("POST", "/patients/{patient_id}/join"): {"other": "00000000-0000-4000-8000-000000000006", "reason": "twice", "shown": "x"},
        ("POST", "/chart-joins/{join_id}/separate"): {"reason": "two people"},
        ("POST", "/allergies/{allergy_id}/remove"): {"reason": "entered in error"},
        ("POST", "/patients/{patient_id}/estimates"): {"estimate_id": str(uuid.uuid4()), "version": "x"}, ("POST", "/payment-plans/{payplan_id}/end"): {"reason": "not mine"},
        ("POST", "/patients/{patient_id}/payment-plans"): {"plan_id": str(uuid.uuid4()), "balance": 10, "monthly": 5, "first_on": str(dt.date.today())},
        ("POST", "/problems/{problem_id}/end"): {"outcome": "mistake", "reason": "entered in error"},
        ("POST", "/recalls/{recall_id}/close"): {"reason": "moved away"},
        ("POST", "/patients/{patient_id}/portal"): {"to": "phone", "contact": "2145550100"}, ("POST", "/patients/{patient_id}/portal/hide"): {"study_id": str(uuid.uuid4()), "release_id": str(uuid.uuid4())},
        ("POST", "/patients/{patient_id}/portal/release"): {"studies": [{"study_id": str(uuid.uuid4()), "image_revision": 1}]},
        ("POST", "/patients/{patient_id}/payments"): {"payment_id": "00000000-0000-4000-8000-000000000002", "amount": 5, "method": "cash"},
        ("POST", "/patients/{patient_id}/write-offs"): {"payment_id": "00000000-0000-4000-8000-000000000004", "amount": 5, "reason": "not mine", "claim_id": "00000000-0000-4000-8000-000000000005"},
        ("POST", "/claims/{claim_id}/bill-patient"): {"reason": "no insurance", "amount": 100, "not_insured": True},
        ("PATCH", "/users/{user_id}"): {"full_name": "Not Theirs", "email": "not.theirs@demo.example"},
        ("POST", "/users/{user_id}/role"): {"role": "admin"},
        ("POST", "/users/{user_id}/disabled"): {"disabled": True},
        ("POST", "/payments/{payment_id}/void"): {"payment_id": "00000000-0000-4000-8000-000000000003", "reason": "not mine"},
    }
    sign = c.post(f"/encounters/{other['encounter_id']}/process", headers=heads["provider@other"],
                  json={"transcript": "x"})   # their encounter is signed: 409 even for them
    assert sign.status_code == 409
    before = snapshot(env["owner"], other["clinic"])
    names = ("Dummyson", "Samplewood", "Finn", "Gia")
    tried = 0
    for (method, path), allowed in POLICY.items():
        if "{" not in path:
            continue
        for eid_key in (("encounter_id", "open") if "{encounter_id}" in path else (None,)):
            ids = {**other, **({"encounter_id": other[eid_key]} if eid_key else {})}
            u = path.format(**ids)
            body = bodies.get((method, path), {})
            if path.endswith("/sign"):
                body = {"draft_version": 1, "findings": {"assessment_text": "x"}, "billing": {
                    "visit_code": {"code": "92012", "description": "", "modifiers": []}, "procedures": [],
                    "diagnostics": [], "icd10_codes": [{"code": "H25.12", "description": "", "eye": "OS"}],
                    "ncci_flags": []}}
            for role in allowed:
                if path.endswith(("/instances", "/report")):   # an upload is a raw file body, not JSON
                    r = c.post(u + "?eye=OD", headers={**heads[f"{role}@demo"], "Content-Type": "image/png"},
                               content=PNG)
                else:
                    r = c.request(method, u, headers=heads[f"{role}@demo"], json=body)
                tried += 1
                assert r.status_code in (404, 409, 422), (method, u, role, r.status_code, r.text)
                assert not any(n in r.text for n in names), (method, path, role)
    assert tried > 60
    # list endpoints never show them either
    for role, path in (("admin", "/encounters"), ("frontdesk", "/appointments"), ("frontdesk", "/recalls"), ("frontdesk", "/surgeries/open"),
                       ("biller", "/claims"), ("biller", "/second-claims"), ("biller", "/patients/search"), ("biller", "/balances"), ("biller", "/payment-plans/late"), ("biller", "/approvals"),
                       ("biller", "/stock"), ("frontdesk", "/documents"), ("biller", "/stock/given"), ("technician", "/stock/open"), ("frontdesk", "/glasses-shop"), ("frontdesk", "/glasses-shop/open"), ("frontdesk", "/frames"), ("frontdesk", "/surveys"), ("admin", "/notices"), ("admin", "/reports/feedback"), ("admin", "/reports/owner"), ("admin", "/reports/owner/rows?kind=owed"), ("admin", "/reports/owner/rows?kind=unbilled"), ("admin", "/reports/quality"), ("admin", "/reports/quality/rows?measure=130&group=not")):
        r = c.post(path, headers=heads[f"{role}@demo"], json={}) if path.endswith("/search") else c.get(path, headers=heads[f"{role}@demo"])
        assert r.status_code == 200, path
        text = r.text
        assert not any(str(other[k]) in text for k in ("patient_id", "encounter_id", "claim_id", "second_id", "appointment_id",
                                                       "recall_id", "auth_id", "lot_id", "draw_id", "document_id", "order_id", "frame_id")), path
    # the audit log holds only the demo clinic's rows: no READ of theirs, and each refused attempt as FAILED
    log = c.get("/audit?limit=1000", headers=heads["admin@demo"]).json()
    theirs = {str(other[k]) for k in ("patient_id", "encounter_id", "open", "claim_id", "study_id", "task_id",
                                      "instance_id", "letter_id", "paper_id", "call_id")}
    assert all(l["clinic_id"] != other["clinic"] for l in log)
    assert not [l for l in log if l["action"] == "READ" and l["record_id"] in theirs]
    failed = [l for l in log if l["action"] == "FAILED" and set(map(str, l["detail"]["path_params"].values())) & theirs]
    assert len(failed) >= 40 and all(l["user_id"] and l["detail"]["status"] in (404, 409, 422) for l in failed)
    for role in ("technician", "frontdesk", "biller"):
        text = c.get(f"/tasks?role={role}", headers=heads["admin@demo"]).text
        assert other["task_id"] not in text and not any(n in text for n in names)
    assert snapshot(env["owner"], other["clinic"]) == before


# ---------- the database itself ----------

def test_every_table_the_api_can_read_has_row_level_security(env):
    with psycopg.connect(env["owner"]) as conn:
        rows = conn.execute(
            "SELECT c.relname, c.relrowsecurity, has_table_privilege('ehr_app', c.oid, 'SELECT') FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'").fetchall()
        readable = {t for t, _, sel in rows if sel}
        assert readable and all(rls for t, rls, sel in rows if sel), [t for t, rls, sel in rows if sel and not rls]
        assert "clinics" in readable and "schema_migrations" not in readable
        # every policy filters by the request's clinic
        pol = conn.execute("SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies "
                           "WHERE schemaname = 'public'").fetchall()
        assert {t for t, *_ in pol} == readable
        for t, name, cmd, qual, check in pol:
            assert "current_clinic()" in ((qual or "") + (check or "")), (t, name)
        role = conn.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'ehr_app'").fetchone()
        assert role == (False, False)
        owners = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'ehr_app'")
        assert owners.fetchone()[0] == 0
        # no deletes anywhere; notes and the audit log are insert-only; users: MFA columns only
        for t in readable:
            assert not conn.execute("SELECT has_table_privilege('ehr_app', %s, 'DELETE') OR "
                                    "has_table_privilege('ehr_app', %s, 'TRUNCATE')", (t, t)).fetchone()[0], t
        for t in ("notes", "audit_logs", "clinics", "chart_reviews"):
            assert not conn.execute("SELECT has_table_privilege('ehr_app', %s, 'UPDATE')", (t,)).fetchone()[0], t
        cols = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'users' "
            "AND has_column_privilege('ehr_app', 'users', column_name, 'UPDATE')")}
        assert cols == {"mfa_secret", "mfa_enabled"}


def test_rls_blocks_reads_writes_and_forged_rows(env, other):
    with psycopg.connect(env["owner"]) as owner:
        demo, demo_user = owner.execute("SELECT c.clinic_id, u.user_id FROM clinics c JOIN users u USING (clinic_id) "
                                        "WHERE c.name = 'Demo Eye Clinic' AND u.role = 'provider'").fetchone()
        tables = [r[0] for r in owner.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND column_name = 'clinic_id'")]
        # the sign-in counters (migration 010), the sessions (011) and the one-time codes (042) and the machines' keys (070) are not readable by the API role at all, not even
        # its own clinic's rows
        hidden = {t for t in tables if not owner.execute("SELECT has_table_privilege('ehr_app', %s, 'SELECT')",
                                                         (t,)).fetchone()[0]}
        assert hidden == {"auth_attempts", "auth_sessions", "signin_codes", "machine_keys"}
        tables = [t for t in tables if t not in hidden]
        theirs = {t: owner.execute(f"SELECT count(*) FROM {t} WHERE clinic_id = %s", (other["clinic"],)).fetchone()[0]
                  for t in tables}
    assert theirs["patients"] and theirs["billing_claims"] and theirs["notes"] and theirs["clinics"] == 1

    def scoped():
        conn = psycopg.connect(config.DATABASE_URL)
        conn.execute("SELECT set_config('app.clinic_id', %s, false), set_config('app.user_id', %s, false)",
                     (str(demo), str(demo_user)))
        return conn

    with scoped() as conn:
        for t in tables:   # the demo clinic sees none of the other clinic's rows, in any table
            assert conn.execute(f"SELECT count(*) FROM {t} WHERE clinic_id = %s", (other["clinic"],)).fetchone()[0] == 0, t
        for t in ("patients", "encounters", "billing_claims", "tasks", "medications", "appointments", "recalls"):
            n = conn.execute(f"UPDATE {t} SET clinic_id = clinic_id WHERE clinic_id = %s", (other["clinic"],)).rowcount
            assert n == 0, t
        conn.rollback()
    writes = [   # rows claiming the other clinic, or another user in the audit log: refused by the policies
        ("INSERT INTO patients (clinic_id, first_name, last_name, dob) VALUES (%(o)s, 'X', 'Y', '2000-01-01')", {}),
        ("INSERT INTO tasks (clinic_id, patient_id, kind, title, role) VALUES (%(o)s, %(p)s, 'order', 'x', 'admin')", {}),
        ("INSERT INTO notes (clinic_id, encounter_id, version, kind, content) VALUES (%(o)s, %(e)s, 99, 'amendment', '{}')", {}),
        ("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
         "VALUES (%(o)s, %(u)s, 'READ', 'patients', 'x')", {}),
        ("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
         "VALUES (%(d)s, gen_random_uuid(), 'READ', 'patients', 'forged')", {}),   # own clinic, someone else's name
    ]
    for stmt, _ in writes:
        with scoped() as conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(stmt, {"o": other["clinic"], "p": other["patient_id"], "e": other["encounter_id"],
                                    "u": str(demo_user), "d": str(demo)})
    with scoped() as conn:   # but its own audit rows in its own name still work
        conn.execute("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
                     "VALUES (%s, %s, 'READ', 'patients', 'own')", (demo, demo_user))
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # role and password are not the API's to change
            conn.execute("UPDATE users SET role = 'admin' WHERE user_id = %s", (demo_user,))

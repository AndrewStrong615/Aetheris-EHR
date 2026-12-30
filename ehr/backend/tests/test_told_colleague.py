"""POST /tasks: a colleague is asked to do something outside a visit ("Tell the front desk to call Nora", from the assistant on any page)."""
import uuid

import pytest

from tests.test_phase1 import ADMIN, env, login  # noqa: F401  (env: a fresh database for this module)


@pytest.fixture(scope="module")
def h(env):
    return {**{r: login(env["client"], f"{r}@demo.example") for r in ("frontdesk", "technician", "provider", "biller", "admin")}, "elsewhere": login(env["client"], "provider@other.example")}


@pytest.fixture(scope="module")
def pid(env, h):
    return env["client"].post("/patients", headers=h["frontdesk"], json={"first_name": "Synthetic", "last_name": f"Told{uuid.uuid4().hex[:8]}", "dob": "1950-05-05"}).json()["patient_id"]


def of(env, h, role):
    return {t["task_id"]: t for t in env["client"].get("/tasks", headers=h[role]).json()}


def test_it_stands_on_that_roles_list_with_who_asked(env, h, pid):
    c = env["client"]
    for asks, role in (("provider", "frontdesk"), ("frontdesk", "technician"), ("biller", "provider"), ("technician", "biller")):
        r = c.post("/tasks", headers=h[asks], json={"role": role, "title": "  Call her daughter about the glasses ", "patient_id": pid})
        assert r.status_code == 201, r.text
        t = of(env, h, role)[r.json()["task_id"]]
        assert (t["title"], t["patient_id"], t["status"], t["kind"], t["urgent"]) == ("Call her daughter about the glasses", pid, "open", "clinical", False)
        assert t["detail"].startswith("Asked by ") and t["first_name"] == "Synthetic"
        assert r.json()["task_id"] not in of(env, h, asks)
        assert c.post(f"/tasks/{r.json()['task_id']}/done", headers=h[role], json={"resolution": "called"}).status_code == 200


def test_about_nobody_in_particular(env, h):
    r = env["client"].post("/tasks", headers=h["provider"], json={"role": "frontdesk", "title": "Order more printer paper"})
    assert r.status_code == 201 and of(env, h, "frontdesk")[r.json()["task_id"]]["patient_id"] is None


def test_what_was_not_done_comes_to_a_physician(env, h, pid):
    """As every other clinical task: nobody else would tell them."""
    c = env["client"]
    tid = c.post("/tasks", headers=h["provider"], json={"role": "technician", "title": "Repeat the pressure", "patient_id": pid}).json()["task_id"]
    assert c.post(f"/tasks/{tid}/done", headers=h["technician"], json={"resolution": "had gone home", "outcome": "not-done"}).status_code == 200
    assert "Not done: Repeat the pressure" in [t["title"] for t in of(env, h, "provider").values()]


def test_what_is_refused(env, h, pid):
    c, say = env["client"], lambda **x: env["client"].post("/tasks", headers=h["provider"], json={"role": "frontdesk", "title": "call", "patient_id": pid, **x}).status_code
    assert say(role="admin") == say(title="  a ") == say(title="x" * 301) == say(kind="order") == say(urgent=True) == 422
    assert say(patient_id=str(uuid.uuid4())) == 404
    # another clinic's patient does not exist here, and nothing is written there
    before = len(of(env, h, "frontdesk"))
    assert c.post("/tasks", headers=h["elsewhere"], json={"role": "frontdesk", "title": "call", "patient_id": pid}).status_code == 404
    assert c.post("/tasks", json={"role": "frontdesk", "title": "call"}).status_code == 401
    assert len(of(env, h, "frontdesk")) == before

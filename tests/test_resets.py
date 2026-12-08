"""The lecturer's reset (backend/resets.py, routes/resets.py): a student, or a
whole class, starts an exercise from scratch at the next sign-in, and can't see
the work from before it any more; the lecturer still has all of it."""
import copy
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-reset-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exercises, pacing
from backend.main import app

LAB = "reset-lab-test"
COURSE = "reset-course-test"
STEPS = [
    {"label": "A1", "title": "Pull", "text": "Run `docker pull alpine`.", "expect_output": [r"alpine:3\.20"]},
    {"label": "A2", "title": "Read", "text": "Read this."},
    {"label": "A3", "title": "Last", "text": "The end."},
]
GOOD = "docker.io/library/alpine:3.20\n"


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        lab = copy.deepcopy(exercises.get("ex3-mcalc"))
        lab.update({"exercise_id": LAB, "steps": copy.deepcopy(STEPS), "pacing": "class", "open_steps": 1,
                    "title_en": "Reset lab"})
        exercises._LOADED[LAB] = lab
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) "
                      "VALUES ('Reset Teacher', 'RS-T', 'teacher')")
            c.execute("INSERT OR IGNORE INTO courses (course_id, name, default_exercise) VALUES (?, 'Reset class', ?)",
                      (COURSE, LAB))
            c.execute("INSERT OR IGNORE INTO course_exercises (course_id, exercise_id) VALUES (?, ?)", (COURSE, LAB))
        yield tc
        exercises._LOADED.pop(LAB, None)


@pytest.fixture
def teacher(client):
    tok = client.post("/api/login", json={"code": "RS-T", "password": "RS-T"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def _login(tc, code, course=None):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
        uid = c.execute("SELECT id FROM users WHERE login_code = ?", (code,)).fetchone()["id"]
        if course:
            c.execute("INSERT OR IGNORE INTO course_members (course_id, user_id) VALUES (?, ?)", (course, uid))
    tok = tc.post("/api/login", json={"code": code, "password": code}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}, uid


def _session(tc, h, course=None):
    body = {"exercise_id": LAB, **({"course_id": course} if course else {})}
    exercises.set_active(LAB)  # students outside every course open the active exercise
    try:
        r = tc.post("/api/sessions", json=body, headers=h)
    finally:
        exercises.set_active("ex3-mcalc")
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def _gone(tc, h, sid) -> bool:
    """Is the session gone for its student (every read refused with 410)?"""
    codes = {tc.get(path, headers=h).status_code for path in (
        f"/api/transcript/{sid}", f"/api/steps/state/{sid}", f"/api/my-work/{sid}", f"/api/probes/pending/{sid}")}
    return codes == {410}


def test_a_reset_student_starts_from_scratch_and_the_teacher_keeps_everything(client, teacher):
    h, uid = _login(client, "RS-1")
    old = _session(client, h)
    r = client.post(f"/api/transcript/{old}", headers=h, json={"client": "t", "entries": [
        {"author": "tutor", "kind": "step", "step": 1, "content": "### Step A1"},
        {"author": "student", "kind": "text", "content": "my question before the reset"}]})
    assert r.status_code == 200, r.text
    r = client.post("/api/steps/finish", headers=h, json={"session_id": old, "step": 1, "output": GOOD})
    assert r.json()["status"] == "done", r.text
    assert client.get(f"/api/steps/state/{old}", headers=h).json()["current"] == 2
    # The same session comes back at every sign-in until the reset.
    assert _session(client, h) == old

    r = client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher, json={"user_ids": [uid]})
    assert r.status_code == 200, r.text
    assert (r.json()["students"], r.json()["sessions"]) == (1, 1)

    # The student can't read or add to the old session any more.
    assert _gone(client, h, old)
    r = client.get(f"/api/transcript/{old}", headers=h)
    assert "reset" in r.json()["detail"]
    r = client.post(f"/api/transcript/{old}", headers=h, json={"entries": [
        {"author": "student", "kind": "text", "content": "late"}]})
    assert r.status_code == 410

    # The next sign-in: a new session, at the first step, with an empty chat.
    new = _session(client, h)
    assert new != old
    assert client.get(f"/api/steps/state/{new}", headers=h).json()["current"] == 1
    t = client.get(f"/api/transcript/{new}", headers=h, params={"from_restart": "true"}).json()
    assert t["entries"] == [] and t["restart"] is None

    # The teacher still reads all of it, and sees which work was reset, by whom.
    t = client.get(f"/api/transcript/{old}", headers=teacher).json()
    assert any(e["content"] == "my question before the reset" for e in t["entries"])
    assert client.get(f"/api/students/{old}/messages", headers=teacher).status_code == 200
    view = client.get(f"/api/exercises/{LAB}/resets", headers=teacher).json()
    earlier = [e for e in view["earlier"] if e["username"] == "RS-1"]
    assert [e["session_id"] for e in earlier] == [old] and earlier[0]["reset_by"] == "Reset Teacher"
    now = [s for c in view["courses"] for s in c["students"] if s["username"] == "RS-1"]
    assert [(s["session_id"], s["step"]) for s in now] == [(new, 1)]

    # The class page shows the new session only.
    live = [s["session_id"] for s in client.get("/api/students", headers=teacher).json()]
    assert new in live and old not in live
    rows = [s for c in client.get(f"/api/pacing/{LAB}", headers=teacher).json()["courses"]
            for s in c["students"] if s["username"] == "RS-1"]
    assert [s["session_id"] for s in rows] == [new]


def test_what_waited_in_the_old_session_closes(client, teacher):
    h, _ = _login(client, "RS-2")
    sid = _session(client, h)
    pid = client.post("/api/probe/send", headers=teacher,
                      json={"session_id": sid, "bodies": ["What is a namespace?"]}).json()["probe_ids"][0]
    with db.conn() as c:
        rid = c.execute("INSERT INTO pending_reviews (session_id, question, variant_nudge, variant_normal, "
                        "variant_more) VALUES (?, 'Why?', '', '', '')", (sid,)).lastrowid
        cid = c.execute("INSERT INTO step_checks (session_id, step, answer) VALUES (?, 1, 'out')", (sid,)).lastrowid

    # From the student's card: the reset names the session.
    r = client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher, json={"session_ids": [sid]})
    assert r.status_code == 200 and r.json()["sessions"] == 1, r.text
    with db.conn() as c:
        assert c.execute("SELECT status FROM probes WHERE id = ?", (pid,)).fetchone()["status"] == "cancelled"
        assert c.execute("SELECT status FROM pending_reviews WHERE id = ?", (rid,)).fetchone()["status"] == "deleted"
        assert c.execute("SELECT status FROM step_checks WHERE id = ?", (cid,)).fetchone()["status"] == "reset"


def test_the_whole_class_starts_over_and_no_one_else(client, teacher):
    ex = exercises.get(LAB)
    ha, ua = _login(client, "RS-A", course=COURSE)
    hb, _ = _login(client, "RS-B", course=COURSE)
    hc, _ = _login(client, "RS-C")  # outside every course
    a, b, other = _session(client, ha, COURSE), _session(client, hb, COURSE), _session(client, hc)
    pacing.set_released(ex, COURSE, 3)
    pacing.set_released(ex, "", 2)
    menu = client.get("/api/my-exercises", headers=ha).json()["courses"]
    assert next(e for c in menu for e in c["exercises"] if e["exercise_id"] == LAB)["last_active_at"]

    r = client.post(f"/api/exercises/{LAB}/resets/class", headers=teacher, json={"course_id": COURSE})
    assert r.status_code == 200, r.text
    assert r.json()["students"] == 2
    assert _gone(client, ha, a) and _gone(client, hb, b)
    assert client.get(f"/api/steps/state/{other}", headers=hc).status_code == 200
    # The class's open steps are back to the lab's start; the other class keeps its own.
    assert pacing.released(ex, COURSE) == 1 and pacing.released(ex, "") == 2
    # The exercise menu has no trace of the earlier work either.
    menu = client.get("/api/my-exercises", headers=ha).json()["courses"]
    assert next(e for c in menu for e in c["exercises"] if e["exercise_id"] == LAB)["last_active_at"] is None


def test_one_student_reset_leaves_the_class_alone(client, teacher):
    ex = exercises.get(LAB)
    hd, ud = _login(client, "RS-D", course=COURSE)
    he, _ = _login(client, "RS-E", course=COURSE)
    d, e = _session(client, hd, COURSE), _session(client, he, COURSE)
    pacing.set_released(ex, COURSE, 2)
    assert client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher,
                       json={"user_ids": [ud]}).status_code == 200
    assert _gone(client, hd, d)
    assert client.get(f"/api/steps/state/{e}", headers=he).status_code == 200
    assert pacing.released(ex, COURSE) == 2
    # Resetting again changes nothing more.
    r = client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher, json={"user_ids": [ud]})
    assert r.json()["sessions"] == 0


def test_only_the_teacher_resets(client, teacher):
    h, uid = _login(client, "RS-F")
    _session(client, h)
    assert client.post(f"/api/exercises/{LAB}/resets/students", headers=h, json={"user_ids": [uid]}).status_code == 403
    assert client.post(f"/api/exercises/{LAB}/resets/class", headers=h, json={}).status_code == 403
    assert client.get(f"/api/exercises/{LAB}/resets", headers=h).status_code == 403
    assert client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher, json={}).status_code == 400
    assert client.post("/api/exercises/no-such-lab/resets/class", headers=teacher, json={}).status_code == 404

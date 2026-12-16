"""An exercise given as an exam (exercise.yaml `exam: true`, backend/exam.py):
an answer is only recorded (no grade, no reason, never held for the teacher),
the tutor is told not to grade, and students can't download their work. The
teacher still sees every answer and grade."""
import copy
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-exam-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exam, exercises, pacing, prompting
from backend.agents import grader
from backend.main import app

LAB = "exam-lab-test"
Q1 = "Why is the kernel the same in both containers?"
STEPS = [
    {"label": "A1", "title": "Pull", "text": "Run `docker pull alpine`.",
     "expect_output": [r"alpine:3\.20"],
     "quiz": [{"q": Q1, "answer": "A container has no kernel of its own.", "always": True}]},
    {"label": "A2", "title": "Read", "text": "Read this."},
]
GOOD = "docker.io/library/alpine:3.20\n"


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        lab = copy.deepcopy(exercises.get("ex3-mcalc"))
        lab.update({"exercise_id": LAB, "steps": copy.deepcopy(STEPS), "pacing": "class", "open_steps": 2,
                    "exam": True})
        exercises._LOADED[LAB] = lab
        exercises.set_active(LAB)  # students outside every course open the active exercise
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) "
                      "VALUES ('Exam Teacher', 'EXM-T', 'teacher')")
        yield tc
        exercises.set_active("ex3-mcalc")
        exercises._LOADED.pop(LAB, None)


@pytest.fixture
def teacher(client):
    tok = client.post("/api/login", json={"code": "EXM-T", "password": "EXM-T"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def grade(monkeypatch):
    """The grader gives 0/2 with a reason that gives the answer away."""
    async def fake_grade(question, answer, params, reference=None):
        return 0, "The right answer: containers share the host's kernel."

    monkeypatch.setattr(grader, "grade", fake_grade)


def _student(tc, code):
    with db.conn() as c:
        c.execute("INSERT INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
    tok = tc.post("/api/login", json={"code": code, "password": code}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    sid = tc.post("/api/sessions", json={"exercise_id": LAB}, headers=h).json()["session_id"]
    return h, sid


def _state(tc, h, sid):
    r = tc.get(f"/api/steps/state/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _answer_quiz(tc, h, sid, answer="no idea"):
    r = tc.post("/api/steps/finish", headers=h, json={"session_id": sid, "step": 1, "output": GOOD})
    assert r.status_code == 200 and r.json()["quiz"] == 1, r.text
    probe = tc.get(f"/api/probes/pending/{sid}", headers=h).json()[0]
    r = tc.post("/api/probes/answer", headers=h, json={"probe_id": probe["id"], "answer": answer})
    assert r.status_code == 200, r.text
    return probe, r.json()


def _session_row(sid):
    with db.conn() as c:
        return dict(c.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone())


def test_exam_is_validated_and_off_by_default():
    base = {"exercise_id": "x", "title_en": "x", "default_mode": "mentor", "brief_md": "x",
            "variants": [{"id": "v1", "params": {}, "test_inputs": []}]}
    for value in (True, False):
        exercises._validate({**base, "exam": value}, "t")
    with pytest.raises(ValueError, match="exam"):
        exercises._validate({**base, "exam": "yes"}, "t")
    assert not exam.enabled({}) and not exam.enabled(None) and exam.enabled({"exam": True})


def test_an_exam_answer_is_only_recorded(client, teacher, grade):
    h, sid = _student(client, "EXM-S1")
    probe, r = _answer_quiz(client, h, sid)
    # No grade, no reason, and not held: a held answer would say it was wrong.
    assert r == {"auto_grade": None, "why": None, "review": False, "exam": True}
    st = _state(client, h, sid)
    assert st["quiz_review"] == 0 and st["open"] and st["step"]["label"] == "A2"

    # The teacher sees the answer, the grade and the grader's reason as usual.
    view = client.get(f"/api/pacing/{LAB}", headers=teacher).json()
    row = next(s for c in view["courses"] for s in c["students"] if s["username"] == "EXM-S1")["quiz"][0]
    assert (row["id"], row["answer"], row["grade"], row["review"]) == (probe["id"], "no idea", 0, None)
    assert "host's kernel" in row["why"]


def test_a_question_the_teacher_sent_is_only_recorded_too(client, teacher, grade):
    h, sid = _student(client, "EXM-S2")
    pid = client.post("/api/probe/send", headers=teacher,
                      json={"session_id": sid, "bodies": ["What is a namespace?"]}).json()["probe_ids"][0]
    r = client.post("/api/probes/answer", headers=h, json={"probe_id": pid, "answer": "a box"})
    assert r.status_code == 200 and r.json()["exam"] is True and r.json()["auto_grade"] is None


def test_an_answer_held_before_the_exam_began_shows_no_grade(client, teacher, grade):
    ex = exercises.get(LAB)
    ex["exam"] = False
    try:
        h, sid = _student(client, "EXM-S3")
        probe, r = _answer_quiz(client, h, sid)
        assert r["review"] is True  # not an exam yet: 0/2 waits for the teacher
    finally:
        ex["exam"] = True
    assert pacing.review_answer(ex, probe["id"], approve=True, grade=2)
    notes = client.get(f"/api/transcript/{sid}", headers=h, params={"origin": "server"}).json()["entries"]
    assert len(notes) == 1 and "2/2" not in notes[0]["content"]


def test_the_tutor_is_told_not_to_grade(client):
    h, sid = _student(client, "EXM-S4")
    assert exam.TUTOR_BLOCK in prompting.system_prompt_for(_session_row(sid))
    ex = exercises.get(LAB)
    ex["exam"] = False
    try:
        assert exam.TUTOR_BLOCK not in prompting.system_prompt_for(_session_row(sid))
    finally:
        ex["exam"] = True


def test_students_cant_download_their_work_but_the_teacher_can(client, teacher):
    h, sid = _student(client, "EXM-S5")
    assert client.get(f"/api/my-work/{sid}", headers=h).status_code == 403
    assert client.get(f"/api/my-work/{sid}", headers=teacher).status_code == 200
    ex = exercises.get(LAB)
    ex["exam"] = False
    try:
        assert client.get(f"/api/my-work/{sid}", headers=h).status_code == 200
    finally:
        ex["exam"] = True


def test_the_chat_and_the_dashboard_are_told(client, teacher):
    h, sid = _student(client, "EXM-S6")
    variant = _session_row(sid)["variant"]
    seen = client.get("/api/exercises/active", headers=h, params={"variant": variant, "session_id": sid}).json()
    assert seen["exam"] is True
    assert client.get(f"/api/exercises/{LAB}", headers=teacher).json()["exam"] is True
    listed = next(e for e in client.get("/api/exercises", headers=teacher).json() if e["exercise_id"] == LAB)
    assert listed["exam"] is True
    plain = next(e for e in client.get("/api/exercises", headers=teacher).json() if e["exercise_id"] == "ex3-mcalc")
    assert plain["exam"] is False


def test_the_editor_turns_the_exam_on_and_off(client, teacher):
    payload = {"exercise_id": "exam-console-test", "title_en": "Exam", "default_mode": "mentor",
               "brief_md": "Answer.", "variants": [{"id": "V-1", "params": {}, "test_inputs": []}]}
    try:
        r = client.post("/api/exercises", json=payload, headers=teacher)
        assert r.status_code == 200, r.text
        assert client.get("/api/exercises/exam-console-test", headers=teacher).json()["exam"] is False
        for value in (True, False, True):
            r = client.put("/api/exercises/exam-console-test", json={**payload, "exam": value}, headers=teacher)
            assert r.status_code == 200, r.text
            assert client.get("/api/exercises/exam-console-test", headers=teacher).json()["exam"] is value
        # An older dashboard sends no exam: the exercise stays an exam.
        assert client.put("/api/exercises/exam-console-test", json=payload, headers=teacher).status_code == 200
        assert client.get("/api/exercises/exam-console-test", headers=teacher).json()["exam"] is True
    finally:
        client.delete("/api/exercises/exam-console-test", headers=teacher)


def test_a_reset_exam_student_starts_the_exam_again(client, teacher):
    """With a reset (backend/resets.py): the old session is gone for the
    student (410, before the exam's 403), and the new one is still an exam."""
    h, old = _student(client, "EXM-S7")
    uid = _session_row(old)["user_id"]
    r = client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher, json={"user_ids": [uid]})
    assert r.status_code == 200 and r.json()["sessions"] == 1, r.text
    assert client.get(f"/api/my-work/{old}", headers=h).status_code == 410
    new = client.post("/api/sessions", json={"exercise_id": LAB}, headers=h).json()["session_id"]
    assert new != old
    seen = client.get("/api/exercises/active", headers=h,
                      params={"variant": _session_row(new)["variant"], "session_id": new}).json()
    assert seen["exam"] is True
    assert client.get(f"/api/my-work/{new}", headers=h).status_code == 403
    assert client.get(f"/api/my-work/{old}", headers=teacher).status_code == 200


def _row(tc, teacher, username):
    view = tc.get(f"/api/pacing/{LAB}", headers=teacher).json()
    return next(s for c in view["courses"] for s in c["students"] if s["username"] == username)


def test_an_exam_output_is_only_recorded(client, teacher):
    h, sid = _student(client, "EXM-S8")
    r = client.post("/api/steps/finish", headers=h, json={"session_id": sid, "step": 1, "output": "nothing like it"})
    d = r.json()
    # Neither "the output looks right" nor what it lacked; the student goes on.
    assert (d["status"], d["ok"], d["missing"], d["exam"], d["recorded"]) == ("done", None, [], True, True), d
    assert _state(client, h, sid)["current"] == 2
    # The teacher sees it flagged, with what it lacked; nothing waits.
    row = _row(client, teacher, "EXM-S8")
    assert row["waiting"] == []
    assert [(f["label"], f["forced"], f["output"]) for f in row["flags"]] == [("A1", False, "nothing like it")]
    assert row["flags"][0]["missing"]
    # A step that checks nothing: nothing recorded to speak of.
    with db.conn() as c:
        c.execute("UPDATE probes SET status = 'cancelled' WHERE session_id = ?", (sid,))
    r = client.post("/api/steps/finish", headers=h, json={"session_id": sid, "step": 2, "output": ""})
    assert (r.json()["status"], r.json()["recorded"]) == ("done", False), r.text


def test_outside_an_exam_a_wrong_output_still_waits(client, teacher):
    ex = exercises.get(LAB)
    ex["exam"] = False
    try:
        h, sid = _student(client, "EXM-S9")
        d = client.post("/api/steps/finish", headers=h,
                        json={"session_id": sid, "step": 1, "output": "nothing like it"}).json()
        assert d["status"] == "missing" and d["missing"] and "exam" not in d
        assert [w["label"] for w in _row(client, teacher, "EXM-S9")["waiting"]] == ["A1"]
    finally:
        ex["exam"] = True


def test_a_pasted_output_never_finishes_an_exam_step_by_itself(client):
    h, sid = _student(client, "EXM-S10")
    d = client.post("/api/steps/detect", headers=h, json={"session_id": sid, "text": GOOD}).json()
    assert d["kind"] == "maybe" and "matched" not in d, d
    # What the chat asks by after "Done" is the wording, the same for right and wrong output.
    wrong = client.post("/api/steps/detect", headers=h, json={"session_id": sid, "text": "nothing like it"}).json()
    assert wrong == d and d["reads_like_question"] is False
    ex = exercises.get(LAB)
    ex["exam"] = False
    try:
        assert client.post("/api/steps/detect", headers=h, json={"session_id": sid, "text": GOOD}).json()["kind"] == "output"
    finally:
        ex["exam"] = True

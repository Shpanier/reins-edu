"""The lecturer sends students the exact answer (backend/sent_answers.py,
routes/answers.py): a question's model answer, a step's correct result, its
guided solution, or the lecturer's own text, to one student, chosen students or
the whole class. It reaches the chat as an answer card and the tutor's memory,
and is flagged for grading."""
import copy
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-answer-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exercises, sent_answers
from backend.main import app

LAB = "answers-lab-test"
COURSE = "answers-course-test"
STEPS = [
    {"label": "A1", "title": "Pull", "text": "Pull the image.", "expect_output": [r"alpine:3\.20"],
     "expected": "The image is on the machine.", "expected_output": "alpine   3.20   1a2b3c\n",
     "quiz": [{"q": "What does pull do?", "answer": "It downloads the image's layers.", "always": True}],
     "solution": {"source": "document", "path": [
         {"do": "Pull it", "code": "docker pull alpine:3.20", "why": "The run needs it locally.",
          "output": "Status: Downloaded"},
         {"do": "Check it, for @room", "code": "docker image ls alpine"}],
         "mistakes": ["SECRET-MISTAKE-NOTE"], "say_in_class": "SECRET-CLASS-NOTE"}},
    {"label": "A2", "title": "Read", "text": "Read this."},
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        lab = copy.deepcopy(exercises.get("ex3-mcalc"))
        lab.update({"exercise_id": LAB, "steps": copy.deepcopy(STEPS), "pacing": "class", "open_steps": 2,
                    "title_en": "Answers lab", "brief_md": "A small lab.",
                    "param_labels": [{"key": "room", "label": "Room"}],
                    "variants": [{"id": "v1", "params": {"room": "B-12"}, "test_inputs": []}]})
        exercises._LOADED[LAB] = lab
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) "
                      "VALUES ('Answers Teacher', 'AN-T', 'teacher')")
            c.execute("INSERT OR IGNORE INTO courses (course_id, name, default_exercise) VALUES (?, 'Answers class', ?)",
                      (COURSE, LAB))
            c.execute("INSERT OR IGNORE INTO course_exercises (course_id, exercise_id) VALUES (?, ?)", (COURSE, LAB))
        yield tc
        exercises._LOADED.pop(LAB, None)


@pytest.fixture
def teacher(client):
    tok = client.post("/api/login", json={"code": "AN-T", "password": "AN-T"}).json()["token"]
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
    exercises.set_active(LAB)
    try:
        r = tc.post("/api/sessions", json=body, headers=h)
    finally:
        exercises.set_active("ex3-mcalc")
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def _chat(tc, h, sid) -> list[str]:
    return [e["content"] for e in tc.get(f"/api/transcript/{sid}", headers=h).json()["entries"]]


def test_the_options_hold_each_steps_answers_but_not_the_lecturers_notes(client, teacher):
    r = client.get(f"/api/exercises/{LAB}/answers", headers=teacher)
    assert r.status_code == 200, r.text
    first, second = r.json()["steps"]
    assert (first["n"], first["label"], first["title"]) == (1, "A1", "Pull")
    assert first["questions"] == [{"i": 0, "q": "What does pull do?", "answer": "It downloads the image's layers."}]
    assert "The image is on the machine." in first["result"] and "```text\nalpine   3.20" in first["result"]
    sol = first["solution"]
    assert sol.startswith("**1.** Pull it") and "docker pull alpine:3.20" in sol and "**2.** Check it" in sol
    assert "SECRET" not in sol
    assert second["questions"] == [] and second["result"] == "" and second["solution"] == ""


def test_a_student_cannot_read_or_send_answers(client):
    h, _ = _login(client, "AN-S0")
    assert client.get(f"/api/exercises/{LAB}/answers", headers=h).status_code == 403
    r = client.post(f"/api/exercises/{LAB}/answers/send", headers=h,
                    json={"step": 1, "kind": "text", "text": "x", "whole_class": True})
    assert r.status_code == 403


def test_one_student_gets_the_solution_as_an_answer_card_with_their_own_values(client, teacher):
    h, _ = _login(client, "AN-S1", COURSE)
    sid = _session(client, h, COURSE)
    text = sent_answers.options(exercises.get(LAB))[0]["solution"]
    r = client.post(f"/api/exercises/{LAB}/answers/send", headers=teacher,
                    json={"step": 1, "kind": "solution", "text": text, "session_ids": [sid]})
    assert r.status_code == 200, r.text
    assert r.json()["sent"] == 1
    note = _chat(client, h, sid)[-1]
    assert note.startswith("💬 **Answer from your teacher**: the solution of step A1")
    assert "Check it, for Room: B-12" in note          # @room, with this student's value
    # The tutor's memory has it too.
    with db.conn() as c:
        bodies = [r["body"] for r in c.execute("SELECT body FROM messages WHERE session_id = ?", (sid,))]
    assert any(b.startswith("💬 **Answer from your teacher**") for b in bodies)
    # Flagged for grading: on the session, and in the live list of students.
    flags = client.get(f"/api/sessions/{sid}/sent-answers", headers=teacher).json()
    assert flags[0]["label"] == "A1" and flags[0]["kind"] == "solution"
    row = next(s for s in client.get("/api/students", headers=teacher).json() if s["session_id"] == sid)
    assert row["sent_answers"][0]["kind"] == "solution"


def test_the_whole_class_gets_it_and_nobody_outside_the_course(client, teacher):
    h1, _ = _login(client, "AN-C1", COURSE)
    h2, _ = _login(client, "AN-C2", COURSE)
    h3, _ = _login(client, "AN-OUT")
    s1, s2 = _session(client, h1, COURSE), _session(client, h2, COURSE)
    s3 = _session(client, h3)
    r = client.post(f"/api/exercises/{LAB}/answers/send", headers=teacher,
                    json={"step": 1, "kind": "question", "question": "What does pull do?",
                          "text": "It downloads the image's layers.", "whole_class": True, "course_id": COURSE})
    assert r.status_code == 200, r.text
    assert {"AN-C1", "AN-C2"} <= set(r.json()["students"]) and "AN-OUT" not in r.json()["students"]
    for h, sid in ((h1, s1), (h2, s2)):
        assert _chat(client, h, sid)[-1].startswith(
            "💬 **Answer from your teacher** to the question on step A1: “What does pull do?”")
    assert not any("What does pull do?" in e for e in _chat(client, h3, s3))


def test_chosen_students_by_user_id(client, teacher):
    h1, u1 = _login(client, "AN-P1", COURSE)
    h2, _ = _login(client, "AN-P2", COURSE)
    s1, s2 = _session(client, h1, COURSE), _session(client, h2, COURSE)
    r = client.post(f"/api/exercises/{LAB}/answers/send", headers=teacher,
                    json={"step": 1, "kind": "result", "text": "The image is on the machine.", "user_ids": [u1]})
    assert r.status_code == 200 and r.json()["students"] == ["AN-P1"]
    assert _chat(client, h1, s1)[-1].startswith("💬 **Answer from your teacher**: the correct result of step A1")
    assert not any("correct result of step A1" in e for e in _chat(client, h2, s2))


def test_refusals(client, teacher):
    h, _ = _login(client, "AN-R1", COURSE)
    sid = _session(client, h, COURSE)
    url = f"/api/exercises/{LAB}/answers/send"
    assert client.post(url, headers=teacher, json={"step": 1, "kind": "poem", "text": "x",
                                                   "session_ids": [sid]}).status_code == 400
    assert client.post(url, headers=teacher, json={"step": 1, "kind": "question", "text": "x",
                                                   "session_ids": [sid]}).status_code == 400
    assert client.post(url, headers=teacher, json={"step": 9, "kind": "text", "text": "x",
                                                   "session_ids": [sid]}).status_code == 400
    assert client.post(url, headers=teacher, json={"step": 1, "kind": "text", "text": "",
                                                   "session_ids": [sid]}).status_code == 422
    assert client.post(url, headers=teacher, json={"step": 1, "kind": "text", "text": "x"}).status_code == 400
    assert client.post("/api/exercises/no-such-lab/answers/send", headers=teacher,
                       json={"step": 1, "kind": "text", "text": "x", "whole_class": True}).status_code == 404


def test_a_reset_session_gets_nothing(client, teacher):
    h, uid = _login(client, "AN-RS", COURSE)
    sid = _session(client, h, COURSE)
    assert client.post(f"/api/exercises/{LAB}/resets/students", headers=teacher,
                       json={"session_ids": [sid]}).status_code == 200
    r = client.post(f"/api/exercises/{LAB}/answers/send", headers=teacher,
                    json={"step": 1, "kind": "text", "text": "x", "session_ids": [sid]})
    assert r.status_code == 400


def test_the_first_line_is_in_hebrew_for_a_hebrew_lab():
    lab = {"steps": [{"label": "B2", "title": "שלב בעברית"}], "brief_md": "תרגיל"}
    assert sent_answers.head(lab, "solution", 1) == "💬 **תשובה מהמרצה**: הפתרון של שלב B2"
    assert sent_answers.head(lab, "question", 1, "מה זה?") == "💬 **תשובה מהמרצה** לשאלה על שלב B2: «מה זה?»"
    assert sent_answers.head(lab, "result", 1) == "💬 **תשובה מהמרצה**: התוצאה הנכונה של שלב B2"
    assert sent_answers.head(lab, "text", 1) == "💬 **תשובה מהמרצה** על שלב B2"

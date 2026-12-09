"""Taking steps out on the fly (backend/plans.py, routes/plans.py): the steps'
dependencies from the package, what taking steps out would do, a class's or a
student's path passing over them, the student on such a step moved on, a skipped
step's result sent once, putting steps back, the grade's total, and editing a
step's dependencies into the package."""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-plan-tests")

import pytest
import yaml
from fastapi.testclient import TestClient

from backend import db, exercises, packages, plans
from backend.main import app

LAB = "plan-lab"
COURSE = "plan-course"


def _write_lab(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "exercise.yaml").write_text(f"""exercise_id: {LAB}
title_en: Plan lab
language: python
default_mode: mentor
pacing: class
open_steps: 5
brief_md: |
  Five short steps.
steps:
  - {{label: P1, title: Setup, text: "Set it up."}}
  - {{label: P2, title: Build, text: "Build it."}}
  - {{label: P3, title: Run, text: "Run it."}}
  - {{label: P4, title: Watch, text: "Watch it."}}
  - {{label: P5, title: Extra, text: "Something extra."}}
""", encoding="utf-8")
    teacher = [
        {"expected": "set up", "if_removed": "send_result", "points": {"output": 2, "questions": 0},
         "solution": {"source": "document", "path": [{"do": "Set up like this", "code": "setup --all"}]}},
        {"expected": "built", "needs": [{"step": "P1", "uses": "the setup"}], "if_removed": "send_result",
         "points": {"output": 4, "questions": 2},
         "solution": {"source": "document", "path": [{"do": "Build like this", "code": "build --fast"}]}},
        {"expected": "running", "needs": [{"step": "P2", "uses": "the build"}], "if_removed": "core",
         "points": {"output": 4, "questions": 2}},
        {"expected": "watched", "needs": ["P3"], "points": {"output": 3, "questions": 1}},
        {"expected": "extra", "points": {"output": 2, "questions": 0}},
    ]
    (folder / "teacher.yaml").write_text(yaml.safe_dump({"steps": teacher}, sort_keys=False), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        src = _write_lab(Path(tempfile.mkdtemp()) / LAB)
        r = packages.install_folder(src)
        assert r["ok"], r["errors"]
        exercises.reload_package(LAB)
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Plan T', 'PL-T', 'teacher')")
            c.execute("INSERT OR IGNORE INTO courses (course_id, name, default_exercise) VALUES (?, 'Plan class', ?)",
                      (COURSE, LAB))
            c.execute("INSERT OR IGNORE INTO course_exercises (course_id, exercise_id) VALUES (?, ?)", (COURSE, LAB))
        yield tc


@pytest.fixture
def teacher(client):
    tok = client.post("/api/login", json={"code": "PL-T", "password": "PL-T"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def _student(tc, code):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
        uid = c.execute("SELECT id FROM users WHERE login_code = ?", (code,)).fetchone()["id"]
        c.execute("INSERT OR IGNORE INTO course_members (course_id, user_id) VALUES (?, ?)", (COURSE, uid))
    h = {"Authorization": f"Bearer {tc.post('/api/login', json={'code': code, 'password': code}).json()['token']}"}
    r = tc.post("/api/sessions", json={"exercise_id": LAB, "course_id": COURSE}, headers=h)
    assert r.status_code == 200, r.text
    return h, uid, r.json()["session_id"]


def _state(tc, h, sid):
    r = tc.get(f"/api/steps/state/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _finish(tc, h, sid, n):
    r = tc.post("/api/steps/finish", headers=h, json={"session_id": sid, "step": n, "output": ""})
    assert r.status_code == 200, r.text
    return r.json()


def _chat(tc, h, sid) -> list[dict]:
    return tc.get(f"/api/transcript/{sid}", headers=h).json()["entries"]


def _take_out(tc, teacher, steps, mode, points_mode="rescale", **who):
    r = tc.post(f"/api/exercises/{LAB}/plan", headers=teacher,
                json={"steps": steps, "mode": mode, "points_mode": points_mode, **who})
    assert r.status_code == 200, r.text
    return r.json()


def _put_back(tc, teacher, steps, **who):
    r = tc.post(f"/api/exercises/{LAB}/plan/restore", headers=teacher, json={"steps": steps, **who})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_steps_dependencies_come_from_the_package(client, teacher):
    view = client.get(f"/api/exercises/{LAB}/plan", headers=teacher).json()
    d = {s["label"]: s for s in view["steps"]}
    assert d["P1"]["used_by"] == [2] and d["P2"]["needs"] == [{"n": 1, "label": "P1", "uses": "the setup"}]
    assert d["P4"]["needs"][0]["label"] == "P3" and d["P5"]["needs"] == [] and d["P5"]["used_by"] == []
    assert (d["P1"]["if_removed"], d["P3"]["if_removed"], d["P5"]["if_removed"]) == ("send_result", "core", "remove")
    assert d["P2"]["points"] == {"output": 4, "questions": 2}


def test_bad_dependencies_are_refused():
    ex = exercises.get(LAB)
    def problems(i, **keys):
        trial = {**ex, "steps": [dict(s) for s in ex["steps"]]}
        trial["steps"][i].update(keys)
        return plans.deps_problems(trial)
    assert plans.deps_problems(ex) == []
    assert any("earlier step" in p for p in problems(1, needs=["P3"]))
    assert any("doesn't exist" in p for p in problems(1, needs=["Z9"]))
    assert any("if_removed" in p for p in problems(1, if_removed="maybe"))
    assert any("points" in p for p in problems(1, points={"output": -1}))


def test_what_taking_steps_out_would_do(client, teacher):
    r = client.post(f"/api/exercises/{LAB}/plan/impact", headers=teacher, json={"steps": [2]}).json()
    assert [d["label"] for d in r["dependents"]] == ["P3", "P4"]      # P4 needs P3, which needs P2
    assert r["core"] == [] and r["suggested"] == {"2": "skipped"}
    r = client.post(f"/api/exercises/{LAB}/plan/impact", headers=teacher, json={"steps": [3, 5]}).json()
    assert r["core"] == [3] and [d["label"] for d in r["dependents"]] == ["P4"]
    assert r["suggested"] == {"3": "removed", "5": "removed"}


def test_a_class_passes_over_a_removed_step(client, teacher):
    h, _, sid = _student(client, "PL-S1")
    _take_out(client, teacher, [4], "removed", course_id=COURSE)
    try:
        for n in (1, 2, 3):
            _finish(client, h, sid, n)
        st = _state(client, h, sid)
        assert st["current"] == 5 and st["current_label"] == "P5"
        # Nothing was sent for a removed step.
        assert not any("P4" in e["content"] for e in _chat(client, h, sid))
    finally:
        _put_back(client, teacher, [4], course_id=COURSE)


def test_the_student_on_the_step_is_moved_on_with_a_note(client, teacher):
    h, _, sid = _student(client, "PL-S2")
    assert _state(client, h, sid)["current"] == 1
    r = _take_out(client, teacher, [1], "removed", course_id=COURSE)
    try:
        assert r["moved"] >= 1
        assert _state(client, h, sid)["current"] == 2
        note = [e for e in _chat(client, h, sid) if e["kind"] == "reset"][-1]
        assert "took step P1 out" in note["content"] and "Carry on with step P2" in note["content"]
    finally:
        _put_back(client, teacher, [1], course_id=COURSE)


def test_a_skipped_step_sends_its_solution_once_and_only_to_that_student(client, teacher):
    h, uid, sid = _student(client, "PL-S3")
    h_other, _, sid_other = _student(client, "PL-S4")
    _take_out(client, teacher, [2], "skipped", user_ids=[uid])
    try:
        _finish(client, h, sid, 1)
        assert _state(client, h, sid)["current"] == 3
        cards = [e["content"] for e in _chat(client, h, sid)
                 if e["content"].startswith("💬 **Answer from your teacher**: the solution of step P2")]
        assert len(cards) == 1 and "build --fast" in cards[0] and "This step was taken out" in cards[0]
        # Passing it again (a move, another finish) doesn't send it twice.
        assert plans.deliver_results(exercises.get(LAB), sid) == 0
        sent = client.get(f"/api/sessions/{sid}/sent-answers", headers=teacher).json()
        assert sent[0]["auto"] is True and sent[0]["label"] == "P2"
        # The rest of the class still has P2.
        _finish(client, h_other, sid_other, 1)
        assert _state(client, h_other, sid_other)["current"] == 2
    finally:
        _put_back(client, teacher, [2], user_ids=[uid])


def test_a_students_own_entry_wins_over_the_class(client, teacher):
    h, uid, sid = _student(client, "PL-S5")
    _take_out(client, teacher, [1], "removed", course_id=COURSE)
    _take_out(client, teacher, [1], "skipped", user_ids=[uid])
    try:
        assert _state(client, h, sid)["current"] == 2
        assert any(e["content"].startswith("💬 **Answer from your teacher**: the solution of step P1")
                   for e in _chat(client, h, sid))
    finally:
        _put_back(client, teacher, [1], course_id=COURSE)
        _put_back(client, teacher, [1], user_ids=[uid])


def test_putting_a_step_back_returns_it_to_whoever_has_not_passed_it(client, teacher):
    h_ahead, _, sid_ahead = _student(client, "PL-S6")
    h_behind, _, sid_behind = _student(client, "PL-S7")
    _take_out(client, teacher, [2], "removed", course_id=COURSE)
    _finish(client, h_ahead, sid_ahead, 1)
    assert _state(client, h_ahead, sid_ahead)["current"] == 3
    assert _put_back(client, teacher, [2], course_id=COURSE)["restored"] == 1
    assert _state(client, h_ahead, sid_ahead)["current"] == 3     # not moved back
    _finish(client, h_behind, sid_behind, 1)
    assert _state(client, h_behind, sid_behind)["current"] == 2   # P2 is back


def test_the_grades_total_follows_the_lecturers_choice(client, teacher):
    _take_out(client, teacher, [4], "removed", "rescale", course_id=COURSE)
    _take_out(client, teacher, [5], "removed", "zero", course_id=COURSE)
    try:
        view = client.get(f"/api/exercises/{LAB}/plan", headers=teacher).json()
        g = next(c for c in view["courses"] if c["course_id"] == COURSE)["grading"]
        assert g["total"] == 20 and g["possible"] == 14 and g["granted"] == 0 and g["scale"] == 1.25
        assert [(x["label"], x["points_mode"], x["points"]) for x in g["out"]] == [("P4", "rescale", 4),
                                                                                    ("P5", "zero", 2)]
        _take_out(client, teacher, [5], "removed", "full", course_id=COURSE)
        view = client.get(f"/api/exercises/{LAB}/plan", headers=teacher).json()
        g = next(c for c in view["courses"] if c["course_id"] == COURSE)["grading"]
        assert g["granted"] == 2 and g["possible"] == 14
    finally:
        _put_back(client, teacher, [4, 5], course_id=COURSE)


def test_editing_a_steps_dependencies_writes_them_into_the_package(client, teacher):
    r = client.put(f"/api/exercises/{LAB}/steps/5/deps", headers=teacher,
                   json={"needs": [{"step": "P4", "uses": "what P4 shows"}], "if_removed": "core",
                         "points": {"output": 1, "questions": 1}})
    assert r.status_code == 200, r.text
    assert r.json()["needs"] == [{"n": 4, "label": "P4", "uses": "what P4 shows"}]
    t = yaml.safe_load((packages.exercises_dir() / LAB / "teacher.yaml").read_text(encoding="utf-8"))["steps"][4]
    assert t["needs"] == [{"step": "P4", "uses": "what P4 shows"}] and t["if_removed"] == "core"
    view = client.get(f"/api/exercises/{LAB}/plan", headers=teacher).json()
    assert view["steps"][3]["used_by"] == [5]
    # A need on a later step is refused, and nothing is written.
    bad = client.put(f"/api/exercises/{LAB}/steps/2/deps", headers=teacher, json={"needs": [{"step": "P5"}]})
    assert bad.status_code == 400 and "earlier step" in bad.text
    # Back as it was.
    r = client.put(f"/api/exercises/{LAB}/steps/5/deps", headers=teacher,
                   json={"needs": [], "if_removed": "remove", "points": {"output": 2, "questions": 0}})
    assert r.status_code == 200 and r.json()["needs"] == []


def test_refusals(client, teacher):
    h, _, _ = _student(client, "PL-S8")
    assert client.get(f"/api/exercises/{LAB}/plan", headers=h).status_code == 403
    assert client.post(f"/api/exercises/{LAB}/plan", headers=h,
                       json={"steps": [1], "mode": "removed", "points_mode": "zero"}).status_code == 403
    bad = {"steps": [1], "mode": "gone", "points_mode": "zero", "course_id": COURSE}
    assert client.post(f"/api/exercises/{LAB}/plan", headers=teacher, json=bad).status_code == 400
    bad = {"steps": [9], "mode": "removed", "points_mode": "zero", "course_id": COURSE}
    assert client.post(f"/api/exercises/{LAB}/plan", headers=teacher, json=bad).status_code == 400
    assert client.get("/api/exercises/no-such-lab/plan", headers=teacher).status_code == 404

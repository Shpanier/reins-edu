"""The guided solution of each step (teacher.yaml `solution`): its shape, its
check against the step's expect_output (nothing is run), the dashboard's
editor keeping it, and it never reaching the students, their chat or the
tutor."""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-solution-tests")

import pytest
import yaml
from fastapi.testclient import TestClient

from backend import db, exercises, packages, pacing, prompting
from backend.main import app

LAB = "sol-lab"
MARK = "SOLMARK"  # in every part of the solutions: must never show up for a student


def _solution(n: int, output: str) -> dict:
    return {
        "source": "model",
        "checked": True,
        "path": [{"do": f"{MARK} do {n}", "code": f"print('{MARK} code {n}')\n", "why": f"{MARK} why {n}",
                  "output": output}],
        "mistakes": [f"{MARK} mistake {n}"],
        "say_in_class": f"{MARK} say {n}",
    }


def _write_lab(folder: Path, teacher_steps=None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "exercise.yaml").write_text(f"""# kept comment
exercise_id: {LAB}
title_en: Solution lab
language: python
default_mode: mentor
pacing: class
open_steps: 3
brief_md: |
  Three short steps.
steps:
  - label: A1
    title: Sum
    text: |
      Print the sum of 1 to 5 as `total: 15`.
  - label: A2
    title: Hello
    text: |
      Print hello.
  - label: A3
    title: Bye
    text: |
      Print bye.
""", encoding="utf-8")
    steps = teacher_steps if teacher_steps is not None else [
        {"expected": "15", "expect_output": [{"match": r"^total: 15$", "hint": "the total"}],
         "solution": _solution(1, f"total: 15\n{MARK} output 1\n")},
        {"expected": "hello", "expect_output": ["^hello$"], "quiz": [{"q": "What printed it?", "answer": "print"}],
         "solution": _solution(2, "hello\n")},
        {"expected": "bye", "solution": _solution(3, "bye\n")},
    ]
    (folder / "teacher.yaml").write_text(yaml.safe_dump({"steps": steps}, allow_unicode=True, sort_keys=False),
                                         encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Sol T', 'SOL-T', 'teacher')")
        src = _write_lab(Path(tempfile.mkdtemp()) / LAB)
        r = packages.install_folder(src)
        assert r["ok"], r["errors"]
        exercises.reload_package(LAB)
        yield tc
        exercises.set_active("ex3-mcalc")


def _th(tc):
    tok = tc.post("/api/login", json={"code": "SOL-T", "password": "SOL-T"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def _student(tc, code):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
    tok = tc.post("/api/login", json={"code": code, "password": code}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


# --- shape and check -------------------------------------------------------------------


def test_the_solution_is_checked_against_the_steps_checks_without_running_anything():
    step = {"expect_output": [{"match": r"^total: 15$"}], "solution": _solution(1, "total: 15\n")}
    assert pacing.solution_passes(step)
    assert not pacing.solution_passes({**step, "solution": _solution(1, "total: 14\n")})
    # Outputs of several actions count together.
    two = {"source": "model", "path": [{"do": "a", "output": "x\n"}, {"do": "b", "output": "total: 15"}]}
    assert pacing.solution_passes({"expect_output": ["^x$", "^total: 15$"], "solution": two})
    # No checks, or no output: nothing was checked.
    assert not pacing.solution_passes({"solution": _solution(1, "total: 15\n")})
    assert not pacing.solution_passes({"expect_output": ["^x$"], "solution": {"source": "model", "path": [{"do": "a"}]}})
    assert pacing.solution_output(two) == "x\ntotal: 15"


def test_validation_of_the_solution(tmp_path):
    ok = packages.validate_package(_write_lab(tmp_path / "ok" / LAB))
    assert ok["ok"], ok["errors"]
    assert ok["summary"]["solutions"] == 3 and ok["summary"]["solutions_checked"] == 3
    # Step 3 has no checks, yet its solution says checked: a warning.
    assert any(w.startswith("step 3:") and "checked" in w for w in ok["warnings"])

    bad_steps = [
        {"solution": {"source": "guess", "path": [{"do": "x"}]}},
        {"solution": {"source": "model", "path": [{"code": "no do"}], "extra": 1}},
        {"solution": "just text"},
    ]
    bad = packages.validate_package(_write_lab(tmp_path / "bad" / LAB, bad_steps))
    text = "\n".join(bad["errors"])
    assert not bad["ok"]
    assert "step 1: the guided solution's `source:` must be document or model" in text
    assert "step 2: the guided solution has unknown key(s) extra" in text
    assert "step 2: action 1 of the guided solution needs `do:`" in text
    assert "step 3: the guided solution (`solution:`) must be a mapping" in text


# --- the editor keeps it --------------------------------------------------------------


def _payload(full: dict) -> dict:
    keep = ("exercise_id", "title_en", "title_he", "default_mode", "brief_md", "variants", "welcome_suggestions",
            "required_error_strings", "param_labels")
    return {k: full[k] for k in keep}


def _form_steps(full: dict) -> list[dict]:
    """The steps as the dashboard's form sends them: what it edits, and where each was."""
    return [{"title": s["title"], "text": s["text"], "minutes": s["minutes"], "expected": s["expected"] or "",
             "questions": s["questions"], "expected_output": s["expected_output"] or "",
             "expect_output": s["expect_output"], "from_step": n}
            for n, s in enumerate(full["steps"], 1)]


def test_the_teacher_sees_the_solution_in_the_editor(client):
    full = client.get(f"/api/exercises/{LAB}", headers=_th(client)).json()
    sol = full["steps"][0]["solution"]
    assert sol["source"] == "model" and sol["checked"] is True and sol["path"][0]["do"] == f"{MARK} do 1"


def test_saving_the_form_keeps_the_solution_and_other_teacher_keys(client):
    th = _th(client)
    folder = packages.exercises_dir() / LAB
    before = yaml.safe_load((folder / "teacher.yaml").read_text(encoding="utf-8"))["steps"]
    full = client.get(f"/api/exercises/{LAB}", headers=th).json()
    steps = _form_steps(full)
    steps[0]["text"] = "Print the sum of 1 to 5 again.\n"
    # Swap steps 2 and 3, and add a new step at the end.
    steps[1], steps[2] = steps[2], steps[1]
    steps.append({"title": "New", "text": "Something new.\n", "from_step": 0})
    r = client.put(f"/api/exercises/{LAB}", json={**_payload(full), "steps": steps}, headers=th)
    assert r.status_code == 200, r.text

    teacher = yaml.safe_load((folder / "teacher.yaml").read_text(encoding="utf-8"))["steps"]
    assert teacher[0]["solution"] == before[0]["solution"]
    # The moved steps took their teacher-only keys with them (solution, quiz).
    assert teacher[1]["solution"] == before[2]["solution"] and teacher[1]["expected"] == "bye"
    assert teacher[2]["solution"] == before[1]["solution"] and teacher[2]["quiz"] == before[1]["quiz"]
    assert "solution" not in teacher[3] and "quiz" not in teacher[3]
    ex_text = (folder / "exercise.yaml").read_text(encoding="utf-8")
    assert ex_text.startswith("# kept comment") and MARK not in ex_text and "solution" not in ex_text
    ex = exercises.get(LAB)
    assert [s["label"] for s in ex["steps"][:3]] == ["A1", "A3", "A2"]
    assert ex["steps"][1]["solution"]["say_in_class"] == f"{MARK} say 3"

    # An editor that doesn't send from_step: matched by position, as before.
    full = client.get(f"/api/exercises/{LAB}", headers=th).json()
    old = [{k: v for k, v in s.items() if k != "from_step"} for s in _form_steps(full)]
    assert client.put(f"/api/exercises/{LAB}", json={**_payload(full), "steps": old}, headers=th).status_code == 200
    again = yaml.safe_load((folder / "teacher.yaml").read_text(encoding="utf-8"))["steps"]
    assert [s.get("solution") for s in again] == [s.get("solution") for s in teacher]


def test_a_mapping_teacher_file_keeps_its_keys_too(client, tmp_path):
    th = _th(client)
    by_number = {1: {"expected": "15", "solution": _solution(1, "total: 15\n")}, 3: {"evidence": [
        {"command": "python", "label": "ran python"}]}}
    folder = _write_lab(tmp_path / "map-lab", [])
    (folder / "exercise.yaml").write_text((folder / "exercise.yaml").read_text(encoding="utf-8")
                                          .replace(f"exercise_id: {LAB}", "exercise_id: map-lab"), encoding="utf-8")
    (folder / "teacher.yaml").write_text(yaml.safe_dump({"steps": by_number}), encoding="utf-8")
    assert packages.install_folder(folder)["ok"]
    exercises.reload_package("map-lab")
    full = client.get("/api/exercises/map-lab", headers=th).json()
    assert client.put("/api/exercises/map-lab", json={**_payload(full), "steps": _form_steps(full)},
                      headers=th).status_code == 200
    teacher = yaml.safe_load((packages.exercises_dir() / "map-lab" / "teacher.yaml").read_text(encoding="utf-8"))
    assert teacher["steps"][0]["solution"] == by_number[1]["solution"]
    assert teacher["steps"][2]["evidence"] == by_number[3]["evidence"]


def test_duplicating_keeps_the_solution(client):
    th = _th(client)
    full = client.get(f"/api/exercises/{LAB}", headers=th).json()
    dup = {**_payload(full), "exercise_id": "sol-lab-copy",
           "steps": [{**s, "solution": full["steps"][i]["solution"]} for i, s in enumerate(_form_steps(full))]}
    r = client.post("/api/exercises", json=dup, headers=th)
    assert r.status_code == 200, r.text
    ex = exercises.get("sol-lab-copy")
    assert ex["steps"][0]["solution"]["path"][0]["do"] == f"{MARK} do 1" and "from_step" not in ex["steps"][0]
    # A malformed solution is refused, not stored.
    bad = {**dup, "exercise_id": "sol-lab-bad", "steps": [{**dup["steps"][0], "solution": {"source": "x", "path": []}}]}
    assert client.post("/api/exercises", json=bad, headers=th).status_code == 422
    with db.conn() as c:
        c.execute("DELETE FROM exercises WHERE exercise_id = 'sol-lab-copy'")


# --- never for students or the tutor ----------------------------------------------------


def test_the_solution_never_reaches_students_their_chat_or_the_tutor(client):
    exercises.set_active(LAB)
    h = _student(client, "SOL-S1")
    s = client.post("/api/sessions", json={"exercise_id": LAB}, headers=h).json()
    sid = s["session_id"]
    seen = []

    def got(r):
        assert r.status_code == 200, r.text
        seen.append(r.text)
        return r

    got(client.get(f"/api/exercises/active?variant={s['variant']}&session_id={sid}", headers=h))
    got(client.get("/api/my-exercises", headers=h))
    state = got(client.get(f"/api/steps/state/{sid}", headers=h)).json()
    assert state["open"] and "Print the sum" in state["step"]["markdown"]
    got(client.post("/api/steps/detect", json={"session_id": sid, "text": "total: 15"}, headers=h))
    done = got(client.post("/api/steps/finish", json={"session_id": sid, "step": 1, "output": "total: 15"},
                           headers=h)).json()
    assert done["status"] == "done"
    got(client.get(f"/api/steps/state/{sid}", headers=h))
    got(client.get(f"/api/transcript/{sid}", headers=h))
    got(client.get(f"/api/my-work/{sid}", headers=h))
    for text in seen:
        assert MARK not in text

    # The tutor's whole system prompt (the chat's answers and the review drafts use it).
    with db.conn() as c:
        row = dict(c.execute("SELECT id, exercise, variant, mode, course_id FROM sessions WHERE id = ?",
                             (sid,)).fetchone())
    prompt = prompting.system_prompt_for(row)
    current = exercises.get(LAB)["steps"][1]["text"].strip()
    assert current in prompt  # the step the student is on now
    assert MARK not in prompt and "mistake" not in prompt.lower()

    # Nothing of the package but files/ is served.
    for name in ("teacher.yaml", "exercise.yaml", "source.md", f"{LAB}.zip"):
        assert client.get(f"/api/files/{name}").status_code == 404


def test_the_review_queue_shows_the_lecturer_the_steps_solution(client):
    """Next to a student's question in "Waiting for you", the lecturer sees the
    solution of the step the student is on; a student can't read that queue."""
    exercises.set_active(LAB)
    h = _student(client, "SOL-S2")
    sid = client.post("/api/sessions", json={"exercise_id": LAB}, headers=h).json()["session_id"]
    with db.conn() as c:
        rid = c.execute("INSERT INTO pending_reviews (session_id, question, variant_nudge, variant_normal, "
                        "variant_more) VALUES (?, 'how do I sum?', '', '', '')", (sid,)).lastrowid
    try:
        items = client.get("/api/reviews/pending", headers=_th(client)).json()
        item = next(i for i in items if i["id"] == rid)
        assert item["step"]["n"] == 1 and item["solution"]["say_in_class"] == f"{MARK} say 1"
        assert client.get("/api/reviews/pending", headers=h).status_code == 403
    finally:
        with db.conn() as c:
            c.execute("DELETE FROM pending_reviews WHERE id = ?", (rid,))

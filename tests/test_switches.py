"""The lecturer's switches for what students get (backend/switches.py): all off at
first, each one changes only its own thing, and what must not happen in an exam
doesn't. And which answers the review queue drafts (review_slots), with the
exercise's own answer beside them."""
import asyncio
import copy
import os
import tempfile
import threading
import time

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-switch-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exercises, pacing, packages, prompting, student_llm, switches, textutil
from backend.agents import grader, triage, tutor
from backend.agents import llm as agent_llm
from backend.main import app
from backend.routes import ask as ask_mod
from backend.routes import review as review_mod

LAB = "switch-lab-test"
Q1 = "Which port did you open? Why that one?"
RUBRIC = {2: "the port and a reason", 1: "only one of them"}
STEPS = [
    {"label": "A1", "title": "Run it", "text": "Run `docker run`.", "resume": "Run `docker start web`.",
     "expect_output": [{"match": r"^READY$", "hint": "the line that says it is ready"}, r"secret-pattern-\d+"],
     "quiz": [{"q": Q1, "answer": "8080, because 80 is taken; EXPOSE is only documentation.", "rubric": RUBRIC,
               "always": True}],
     "expected": "The server is up.", "expected_output": "READY\nsecret-pattern-7",
     "solution": {"source": "model", "path": [{"do": "Run it", "code": "docker run -p 8080:80 web"}]}},
    {"label": "A2", "title": "Read", "text": "Read this."},
]
GOOD = "READY\nsecret-pattern-7\n"
_n = iter(range(1, 1000))


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        lab = copy.deepcopy(exercises.get("ex3-mcalc"))
        lab.update({"exercise_id": LAB, "steps": copy.deepcopy(STEPS), "pacing": "class", "open_steps": 2,
                    "brief_md": "# Sheet\n\n## Run\n\n`docker run` <script>alert(1)</script>\n\n## Stop\n\n`docker stop`"})
        exercises._LOADED[LAB] = lab
        exercises.set_active(LAB)
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Switch Teacher', 'SWI-T', 'teacher')")
        yield tc
        exercises.set_active("ex3-mcalc")
        exercises._LOADED.pop(LAB, None)


@pytest.fixture(autouse=True)
def clean(client, monkeypatch):
    """Every test starts with all switches off, review mode off, and no exam."""
    monkeypatch.setattr(ask_mod, "REVIEW_TIMEOUT_SECONDS", 15)
    exercises._LOADED[LAB].pop("exam", None)
    with db.conn() as c:
        c.execute("DELETE FROM system_settings WHERE key LIKE 'switch%' OR key LIKE 'review_%'")
    yield
    with db.conn() as c:
        c.execute("DELETE FROM system_settings WHERE key LIKE 'switch%' OR key LIKE 'review_%'")


@pytest.fixture
def teacher(client):
    tok = client.post("/api/login", json={"code": "SWI-T", "password": "SWI-T"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def student(client):
    code = f"SWI-{next(_n)}"
    with db.conn() as c:
        c.execute("INSERT INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
    tok = client.post("/api/login", json={"code": code, "password": code}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    return h, client.post("/api/sessions", json={"exercise_id": LAB}, headers=h).json()["session_id"]


@pytest.fixture
def graders(monkeypatch):
    """Both graders: what they were given, and what they answer next."""
    class G:
        calls: list = []
        fair: list = []          # the fair grader's next answers
        old = (1, "lacks EXPOSE")
    g = G()
    g.calls, g.fair = [], []

    async def old(question, answer, params, reference=None):
        g.calls.append(("old", answer, reference, None))
        return g.old

    async def new(question, answer, params, reference=None, rubric=None):
        g.calls.append(("fair", answer, reference, rubric))
        return g.fair.pop(0)

    monkeypatch.setattr(grader, "grade", old)
    monkeypatch.setattr(grader, "grade_fair", new)
    return g


@pytest.fixture
def chat_model(monkeypatch):
    """The student-facing model: `say` is what it answers (a function of the system
    prompt, or an exception), `seen` every call."""
    class M:
        say = staticmethod(lambda system: "an answer")
        seen: list = []
    m = M()
    m.seen = []

    async def stream(system, messages, timeout=60.0):
        m.seen.append((system, messages))
        out = m.say(system)
        if isinstance(out, Exception):
            raise out
        yield out

    monkeypatch.setattr(student_llm, "stream_chat", stream)
    return m


@pytest.fixture
def drafts(monkeypatch):
    calls = []

    async def fake(system_prompt, session_id, question, level, course="", model=None, translate_to=None):
        calls.append((level, model))
        return {"en": f"{level} en", "he": f"{level} he", "model": model or "fake", "question_lang": "",
                "question_translation": ""}

    monkeypatch.setattr(tutor, "draft", fake)
    monkeypatch.setattr(agent_llm, "default_model_name", lambda: "fake")
    return calls


def _on(*names):
    switches.set_many({n: True for n in names})


def _finish(tc, st, output=GOOD):
    h, sid = st
    return tc.post("/api/steps/finish", headers=h, json={"session_id": sid, "step": 1, "output": output}).json()


def _open_question(tc, st):
    h, sid = st
    assert _finish(tc, st)["quiz"] == 1
    return tc.get(f"/api/probes/pending/{sid}", headers=h).json()[0]


def _answer(tc, st, probe, answer, **more):
    r = tc.post("/api/probes/answer", headers=st[0], json={"probe_id": probe["id"], "answer": answer, **more})
    assert r.status_code == 200, r.text
    return r.json()


def _probe(pid):
    with db.conn() as c:
        return dict(c.execute("SELECT * FROM probes WHERE id = ?", (pid,)).fetchone())


def _prompt(st):
    with db.conn() as c:
        return prompting.system_prompt_for(dict(c.execute("SELECT * FROM sessions WHERE id = ?", (st[1],)).fetchone()))


def _rows(sql, *args):
    with db.conn() as c:
        return [dict(r) for r in c.execute(sql, args)]


# --- the switches themselves ------------------------------------------------------------------

def test_all_are_off_at_first_and_each_change_is_logged_once(client, teacher, student):
    view = client.get("/api/switches", headers=teacher).json()["switches"]
    assert [s["id"] for s in view] == list(switches.SWITCHES) and not any(s["on"] for s in view)
    before = len(_rows("SELECT 1 FROM switch_log"))
    for _ in range(2):  # the second time nothing changes
        view = client.post("/api/switches", headers=teacher, json={"changes": {"sheet_panel": True}}).json()["switches"]
    assert [s["id"] for s in view if s["on"]] == ["sheet_panel"]
    assert next(s for s in view if s["id"] == "sheet_panel")["since"]
    log = _rows("SELECT name, is_on FROM switch_log ORDER BY id")[before:]
    assert log == [{"name": "sheet_panel", "is_on": 1}]
    assert client.get(f"/api/chat-switches/{student[1]}", headers=student[0]).json() == {
        n: n == "sheet_panel" for n in switches.SWITCHES}


def test_only_the_lecturer_changes_them(client, teacher, student):
    assert client.get("/api/switches", headers=student[0]).status_code == 403
    assert client.post("/api/switches", headers=student[0], json={"changes": {"short_answers": True}}).status_code == 403
    r = client.post("/api/switches", headers=teacher, json={"changes": {"short_answers": True, "nonsense": True}})
    assert r.status_code == 422 and not switches.on("short_answers")  # all or nothing


def test_what_answers_without_the_lecturer_is_off_in_an_exam(client, student):
    _on(*switches.SWITCHES)
    exercises._LOADED[LAB]["exam"] = True
    state = client.get(f"/api/chat-switches/{student[1]}", headers=student[0]).json()
    assert {n for n, on in state.items() if not on} == {"explain_simply", "quick_answers"}


def test_with_every_switch_off_the_tutor_is_told_nothing_new(student):
    off = _prompt(student)
    _on("short_answers", "notice_tries", "mixed_text")
    on = _prompt(student)
    assert on.startswith(off)
    for rule in (switches.SHORT_RULE, switches.TRIES_RULE, switches.MIXED_RULE):
        assert rule in on and rule not in off


# --- 1. fair grading -----------------------------------------------------------------------------

def test_the_rubric_reaches_the_fair_grader_only(client, student, graders):
    probe = _open_question(client, student)
    assert probe["parts"] == 0
    _answer(client, student, probe, "8080")
    assert graders.calls[0][0] == "old"

    _on("fair_grading")
    assert pacing.quiz_rubric(exercises.get(LAB), pacing.quiz_key(Q1)) == "2: the port and a reason; 1: only one of them"


def test_a_partly_right_answer_can_be_completed_once(client, student, graders):
    _on("fair_grading")
    probe = _open_question(client, student)
    assert probe["parts"] == 2 and not probe["to_complete"]
    graders.fair = [(1, "no reason given", "why that port"), (2, "both parts", "")]
    r = _answer(client, student, probe, "8080")
    assert r == {"auto_grade": None, "why": None, "review": False, "missing": "why that port"}  # no grade yet
    open_q = client.get(f"/api/probes/pending/{student[1]}", headers=student[0]).json()[0]
    assert open_q["id"] == probe["id"] and open_q["to_complete"]

    r = _answer(client, student, probe, "because 80 was taken")
    assert (r["auto_grade"], r["review"]) == (2, False)
    row = _probe(probe["id"])
    assert row["answer"] == "8080\n\n➕ because 80 was taken" and row["first_answer"] == "8080"
    kind, graded, _, rubric = graders.calls[-1]
    assert kind == "fair" and graded == row["answer"] and "a reason" in rubric


def test_adding_never_lowers_the_grade_and_there_is_one_chance(client, student, graders):
    _on("fair_grading")
    probe = _open_question(client, student)
    graders.fair = [(1, "first", "why"), (0, "worse", "")]
    _answer(client, student, probe, "8080")
    r = _answer(client, student, probe, "nonsense")
    assert r["auto_grade"] == 1 and _probe(probe["id"])["auto_why"] == "first" and "missing" not in r


def test_the_first_answer_can_stay_as_it_is(client, student, graders):
    _on("fair_grading")
    probe = _open_question(client, student)
    graders.fair = [(1, "first", "why")]
    _answer(client, student, probe, "8080")
    r = _answer(client, student, probe, "", keep_first=True)
    assert r["auto_grade"] == 1 and _probe(probe["id"])["answer"] == "8080"
    assert len(graders.calls) == 1  # not graded again


def test_an_exam_never_says_that_something_is_missing(client, student, graders):
    _on("fair_grading")
    exercises._LOADED[LAB]["exam"] = True
    probe = _open_question(client, student)
    graders.fair = [(1, "no reason given", "why that port")]
    assert _answer(client, student, probe, "8080") == {"auto_grade": None, "why": None, "review": False, "exam": True}
    assert _probe(probe["id"])["auto_grade"] == 1


def test_the_fair_grader_is_told_not_to_take_off_for_what_wasnt_asked():
    crew = grader._build_fair_crew("Why?", "because", {}, "a long model answer", "2: a reason")
    text = crew.tasks[0].description
    assert "never lower the score for it" in text and "2: a reason" in text and "a long model answer" in text


@pytest.mark.parametrize("missing, shown", [
    ("ולמה לא כתבנו 80:80", "ולמה לא כתבנו 80:80"),
    ("למה לא כתבנו 80:80?", "למה לא כתבנו 80:80?"),
    ("שה־port במחשב עלול להיות תפוס על ידי שרת אחר", ""),          # that is the answer
    ("ולמה לא כתבנו 80:80, כי ההרשאות דורשות root במערכת ההפעלה של המחשב שלכם ולכן צריך מספר גבוה", ""),
    ("", ""),
])
def test_what_is_missing_is_said_only_in_the_questions_words(missing, shown):
    assert grader.missing_line("מה עושה -p 8080:80? ולמה לא כתבנו 80:80?", missing) == shown


@pytest.mark.parametrize("body, n", [("Why?", 0), ("What? Why?", 2), ("מה קרה? למה? איך תתקנו?", 3),
                                     ("What does `ls file?.txt ?` print?", 0)])
def test_question_parts(body, n):
    assert textutil.question_parts(body) == n


# --- 2. short answers -----------------------------------------------------------------------------

def test_drafts_are_short_only_with_the_switch_and_never_the_full_answer():
    def text(level):
        return tutor._build_crew("SYS", "T", "Q", level).tasks[0].description
    assert switches.SHORT_RULE not in text("direct")
    _on("short_answers")
    assert switches.SHORT_RULE in text("direct") and switches.SHORT_RULE not in text("full")
    assert "NEVER include the full working solution" in text("direct")
    assert "NEVER include the full working solution" not in text("full") and "FULL ANSWER" in text("full")


# --- 3. "Explain simply" ------------------------------------------------------------------------------

def test_explain_keeps_only_that_it_was_used(client, teacher, student, chat_model):
    h, sid = student
    body = {"session_id": sid, "concept": "what is a-secret-question"}
    assert client.post("/api/explain", headers=h, json=body).status_code == 403  # off
    _on("explain_simply")
    chat_model.say = lambda system: "a-secret-answer"
    r = client.post("/api/explain", headers=h, json=body)
    assert r.status_code == 200 and r.text == "a-secret-answer"
    for table in ("messages", "chat_transcript", "pending_reviews", "explain_uses", "api_audit_log"):
        assert "a-secret" not in str(_rows(f"SELECT * FROM {table}"))
    assert _rows("SELECT step FROM explain_uses WHERE session_id = ?", sid) == [{"step": 1}]
    view = client.get(f"/api/pacing/{LAB}", headers=teacher).json()
    assert [s["explained"] for c in view["courses"] for s in c["students"] if s["session_id"] == sid] == [1]


def test_explain_is_told_which_questions_it_must_not_answer(client, student, chat_model):
    _on("explain_simply")
    _open_question(client, student)
    client.post("/api/explain", headers=student[0], json={"session_id": student[1], "concept": "ports"})
    system = chat_model.seen[0][0]
    assert Q1 in system and "write in English" in system
    assert "Read this." in system  # the step they are on now, so its answer isn't given away


def test_explain_is_off_in_an_exam_and_has_a_limit(client, student, chat_model, monkeypatch):
    from backend.routes import explain
    _on("explain_simply")
    body = {"session_id": student[1], "concept": "ports"}
    monkeypatch.setattr(explain, "MAX_PER_HOUR", 1)
    assert client.post("/api/explain", headers=student[0], json=body).status_code == 200
    assert client.post("/api/explain", headers=student[0], json=body).status_code == 429
    exercises._LOADED[LAB]["exam"] = True
    assert client.post("/api/explain", headers=student[0], json=body).status_code == 403


# --- 4. the sheet ----------------------------------------------------------------------------------

def test_the_sheet_is_html_that_runs_nothing(client, student):
    r = client.get(f"/api/sheet/{student[1]}", headers=student[0]).json()
    assert "<h2" in r["html"] and "<code>docker run</code>" in r["html"]
    assert "<script" not in r["html"] and "&lt;script&gt;" in r["html"]


# --- 5. what was already tried ------------------------------------------------------------------------

def test_a_rejected_output_reaches_the_tutor_and_the_hint_reaches_the_student(client, student):
    r = _finish(client, student, "Error: port is already allocated")
    assert r["status"] == "missing" and r["looked_for"] == []
    assert "already allocated" not in _prompt(student)
    _on("notice_tries")
    r = _finish(client, student, "Error: port is already allocated")
    # Only a check with a hint of the lecturer's: a bare pattern would show the expected output.
    assert r["looked_for"] == ["the line that says it is ready"]
    assert "already allocated" in _prompt(student)
    _finish(client, student)  # passed: nothing is rejected any more
    assert "already allocated" not in _prompt(student)


# --- 7. simple questions don't wait -----------------------------------------------------------------------

def _ask(tc, st, message):
    box = {}
    t = threading.Thread(target=lambda: box.update(r=tc.post(
        "/api/ask", headers=st[0], json={"session_id": st[1], "message": message})), daemon=True)
    t.start()
    return t, box


def _queued(tc, teacher, sid, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        found = [r for r in tc.get("/api/reviews/pending", headers=teacher).json() if r["session_id"] == sid]
        if found:
            return found[0]
        time.sleep(0.05)
    return None


def _sorter(kind):
    """A model that sorts as `kind`, and answers anything else."""
    return lambda system: kind if "You sort a student's question" in system else "Run `docker ps`."


def test_a_simple_question_is_answered_at_once_and_the_lecturer_sees_it(client, teacher, student, chat_model, drafts):
    review_mod._set_setting("review_mode", "on")
    _on("quick_answers")
    chat_model.say = _sorter("syntax")
    r = client.post("/api/ask", headers=student[0], json={"session_id": student[1], "message": "how do I list containers"})
    assert r.text.strip() == "Run `docker ps`." and r.headers["X-Reins-Answer"] == "1"
    assert "X-Reins-Review" not in r.headers and drafts == []
    assert [x for x in client.get("/api/reviews/pending", headers=teacher).json() if x["session_id"] == student[1]] == []
    seen = client.get(f"/api/reviews/answered?exercise_id={LAB}", headers=teacher).json()[0]
    assert (seen["session_id"], seen["slot"], seen["text"]) == (student[1], "auto", "Run `docker ps`.")


@pytest.mark.parametrize("why", ["other", "broken", "exam", "off", "no answer"])
def test_everything_else_waits_for_the_lecturer(client, teacher, student, chat_model, drafts, why):
    review_mod._set_setting("review_mode", "on")
    if why != "off":
        _on("quick_answers")
    if why == "exam":
        exercises._LOADED[LAB]["exam"] = True
    chat_model.say = {
        "other": _sorter("other"), "broken": lambda s: RuntimeError("down"),
        "no answer": lambda s: "syntax" if "You sort" in s else RuntimeError("down"),
    }.get(why, _sorter("syntax"))
    t, box = _ask(client, student, f"is my answer right {why}")
    item = _queued(client, teacher, student[1])
    assert item, "the question didn't reach the lecturer"
    client.post(f"/api/reviews/{item['id']}/select", headers=teacher, json={"chosen": "own", "text": "by hand"})
    t.join(10)
    assert "by hand" in box["r"].text and "X-Reins-Answer" not in box["r"].headers


@pytest.mark.parametrize("reply, kind", [("technical", "technical"), (" Syntax.\n", "syntax"), ("concept", "concept"),
                                         ("other", "other"), ("", "other"), ("banana", "other"),
                                         ("This is a syntax question", "other")])
def test_only_one_known_word_lets_a_question_through(reply, kind):
    assert triage.parse(reply) == kind


def test_the_sorter_knows_the_step_and_the_open_question(client, teacher, student, chat_model, drafts):
    review_mod._set_setting("review_mode", "on")
    _on("quick_answers")
    _open_question(client, student)
    chat_model.say = _sorter("technical")
    r = client.post("/api/ask", headers=student[0], json={"session_id": student[1], "message": "docker is down"})
    assert Q1 in chat_model.seen[0][0] and r.headers.get("X-Reins-Answer") == "1"
    # A concept may be the open question in other words: it waits, whatever the sorter says.
    chat_model.say = _sorter("concept")
    t, box = _ask(client, student, "what is a port")
    item = _queued(client, teacher, student[1])
    assert item
    client.post(f"/api/reviews/{item['id']}/select", headers=teacher, json={"chosen": "own", "text": "by hand"})
    t.join(10)


# --- 8. back after a break ----------------------------------------------------------------------------------

def test_resume_text_is_the_nearest_one_written(client, student):
    ex = exercises.get(LAB)
    assert pacing.resume_text(ex, 1) == pacing.resume_text(ex, 2) == "Run `docker start web`."
    assert pacing.resume_text({"steps": [{"title": "x"}]}, 1) == ""
    state = lambda: client.get(f"/api/steps/state/{student[1]}", headers=student[0]).json()["step"]
    assert "resume" not in state()
    _on("resume_card")
    assert state()["resume"] == "Run `docker start web`."


# --- which answers are drafted, and the answer itself ----------------------------------------------------------

def test_a_direct_answer_in_two_lengths_and_a_short_hint_by_default(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(student_llm, "BEST_MODEL", "claude-opus-5-5")
    plan = review_mod.plan_slots()
    assert [(s["slot"], s["level"], s["model"]) for s in plan] == [
        ("nudge", "nudge", None), ("direct", "direct", "claude-opus-5-5"), ("direct_long", "direct", "claude-opus-5-5")]
    # The long hint too, when the lecturer wants them for every question.
    four = ["nudge", "nudge_long", "direct", "direct_long"]
    review_mod.set_slots(four)
    plan = review_mod.plan_slots()
    assert [s["slot"] for s in plan] == four and [s["level"] for s in plan] == ["nudge", "nudge", "direct", "direct"]
    assert [s["model"] for s in plan] == [None, None, "claude-opus-5-5", "claude-opus-5-5"]
    # The best model's extra answer, when it would be the same direct answer again, isn't drafted.
    review_mod.set_slots([*four, "best"])
    assert [s["slot"] for s in review_mod.plan_slots()] == four
    review_mod._set_setting("review_best_level", "more")
    assert [(s["slot"], s["level"]) for s in review_mod.plan_slots()][-1] == ("best", "more")
    # The lecturer can have the default model write them; and without a key it does.
    review_mod._set_setting("review_direct_by", "default")
    assert {s["model"] for s in review_mod.plan_slots() if s["slot"] != "best"} == {None}
    review_mod._set_setting("review_direct_by", "best")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert {s["model"] for s in review_mod.plan_slots()} == {None}


def test_the_lecturer_chooses_which_answers_are_drafted(client, teacher, student, drafts, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/reviews/config", headers=teacher, json={"slots": ["full", "nudge"]}).json()
    assert r["slots"] == ["nudge", "full"]
    review_mod._set_setting("review_mode", "on")
    t, box = _ask(client, student, "help me")
    item = _queued(client, teacher, student[1])
    end = time.time() + 10
    while len(item["answers"]) < 2 and time.time() < end:
        item = _queued(client, teacher, student[1])
    assert sorted(lvl for lvl, _ in drafts) == ["full", "nudge"]
    # One that isn't on the card, for this question only.
    r = client.post(f"/api/reviews/{item['id']}/regenerate", headers=teacher, json={"slots": ["normal"]})
    assert r.status_code == 200
    # The full answer: sent, flagged as given, and never saved in the bank.
    saved = []
    monkeypatch.setattr(review_mod.bank, "save_answer", lambda *a, **k: saved.append(a))
    r = client.post(f"/api/reviews/{item['id']}/select", headers=teacher,
                    json={"chosen": "full", "lang": "en", "save_to_bank": True}).json()
    t.join(10)
    assert "full en" in box["r"].text and saved == [] and r["saved_to_bank"] is False
    assert [x["kind"] for x in _rows("SELECT kind FROM sent_answers WHERE session_id = ?", student[1])] == ["text"]
    # None at all: the lecturer writes, or sends the exercise's own answer.
    assert client.post("/api/reviews/config", headers=teacher, json={"slots": []}).json()["slots"] == []


def test_the_exercises_own_answer_is_on_the_card_and_costs_no_call(client, teacher, student, drafts):
    client.post("/api/reviews/config", headers=teacher, json={"slots": []})
    review_mod._set_setting("review_mode", "on")
    _open_question(client, student)
    t, box = _ask(client, student, "what should I write")
    item = _queued(client, teacher, student[1])
    assert [x["kind"] for x in item["exact"]] == ["question", "solution", "result"]
    assert item["exact"][0]["question"] == Q1 and "docker run -p 8080:80 web" in item["exact"][1]["text"]
    assert not any(x["personal"] for x in item["exact"])
    r = client.post(f"/api/reviews/{item['id']}/select", headers=teacher, json={
        "chosen": "exact", "exact_kind": "solution", "lang": "en", "text": item["exact"][1]["text"], "save_to_bank": True})
    assert r.status_code == 200 and r.json()["saved_to_bank"] is False
    t.join(10)
    assert "docker run -p 8080:80 web" in box["r"].text and drafts == []
    assert _rows("SELECT step, kind FROM sent_answers WHERE session_id = ?", student[1]) == [{"step": 1, "kind": "solution"}]


def test_an_answer_with_the_students_own_values_is_marked(monkeypatch):
    ex = {**exercises.get(LAB), "variants": [{"id": "v1", "params": {"port": 8123}, "test_inputs": []}],
          "steps": [{"label": "A1", "title": "x", "text": "x", "expected": "Port @port is open"}]}
    monkeypatch.setitem(exercises._LOADED, LAB, ex)
    got = review_mod.exact_answers({"id": "nobody"}, ex, {"n": 1}, "v1")
    assert [(x["kind"], x["personal"]) for x in got] == [("result", True)]
    assert "8123" in got[0]["text"] and "@port" not in got[0]["text"]


def test_a_rubric_can_be_text_or_grades(tmp_path):
    assert pacing.rubric_text("needs a reason") == "needs a reason" and pacing.rubric_text(None) == ""
    assert pacing.rubric_text({2: "both", 0: ""}) == "2: both"


def test_an_author_is_warned_about_crowded_questions_and_long_openings(tmp_path):
    import yaml
    d = tmp_path / "crowded"
    d.mkdir()
    (d / "exercise.yaml").write_text(yaml.safe_dump({
        "exercise_id": "crowded", "title_en": "x", "default_mode": "mentor", "brief_md": "word " * 700,
        "steps": [{"title": "a", "text": "a", "resume": ["not text"]}]}), encoding="utf-8")
    (d / "teacher.yaml").write_text(yaml.safe_dump({"steps": [
        {"quiz": [{"q": "What? Why? How?", "answer": "x", "rubric": 5}]}]}), encoding="utf-8")
    r = packages.validate_package(d)
    assert any("700 words" in w for w in r["warnings"]) and any("3 things at once" in w for w in r["warnings"])
    assert any("rubric" in e for e in r["errors"]) and any("resume" in e for e in r["errors"])

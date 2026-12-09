"""The tutor's memory follows the steps (backend/agents/memory.py, step_context):
in a lab with steps, the step the student is on in full, a digest of every
earlier step from the record, and the last few messages before the step began;
a lab without steps keeps the window of the last messages. Both the review
drafts (session_transcript) and the direct chat (routes/ask.py) use it."""
import copy
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-memory-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exercises, student_llm
from backend.agents import memory
from backend.main import app

LAB = "memory-lab-test"
STEPS = [
    {"label": "A1", "title": "Pull an image", "text": "Pull it.", "expect_output": [{"match": r"v\d", "hint": "the version"}],
     "quiz": [{"q": "What does pull do?", "answer": "It downloads the layers.", "always": True}]},
    {"label": "A2", "title": "Run it", "text": "Run it."},
    {"label": "A3", "title": "Stop it", "text": "Stop it."},
]


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        lab = copy.deepcopy(exercises.get("ex3-mcalc"))
        lab.update({"exercise_id": LAB, "steps": copy.deepcopy(STEPS), "pacing": "class", "open_steps": 3,
                    "title_en": "Memory lab", "brief_md": "A lab with steps."})
        exercises._LOADED[LAB] = lab
        with db.conn() as c:
            c.execute("DELETE FROM system_settings WHERE key = 'review_mode'")
        yield tc
        exercises._LOADED.pop(LAB, None)
        exercises.set_active("ex3-mcalc")


_n = iter(range(1, 1000))


def _session(tc, exercise=LAB):
    code = f"MEM-{next(_n)}"
    with db.conn() as c:
        c.execute("INSERT INTO users (username, login_code, role) VALUES (?, ?, 'student')", (code, code))
    h = {"Authorization": f"Bearer {tc.post('/api/login', json={'code': code, 'password': code}).json()['token']}"}
    exercises.set_active(exercise)
    try:
        r = tc.post("/api/sessions", json={"exercise_id": exercise}, headers=h)
    finally:
        exercises.set_active("ex3-mcalc")
    assert r.status_code == 200, r.text
    return h, r.json()["session_id"]


def _say(sid, at, role, body):
    with db.conn() as c:
        c.execute("INSERT INTO messages (session_id, role, body, mode_at_time, created_at) VALUES (?, ?, ?, 'mentor', ?)",
                  (sid, role, body, at))


def _t(minute, second=0):
    return f"2026-01-01 10:{minute:02d}:{second:02d}"


def _finish_step_1(sid):
    """Step 1 done at 10:30, its output lacking the version; its quiz answered (2/2); its solution sent."""
    with db.conn() as c:
        c.execute("INSERT INTO step_checks (session_id, step, answer, status, delivered, decided_at, missing) "
                  "VALUES (?, 1, 'out', 'approved', 1, ?, ?)", (sid, _t(30), '["the version"]'))
        c.execute("INSERT INTO probes (session_id, body, source, quiz_key, quiz_step, answer, auto_grade, sent_at) "
                  "VALUES (?, 'What does pull do?', 'quiz', 'k1', 1, 'It downloads the layers of the image.', 2, ?)",
                  (sid, _t(31)))
        c.execute("INSERT INTO sent_answers (session_id, exercise, step, kind, text, created_at) "
                  "VALUES (?, ?, 1, 'solution', 'x', ?)", (sid, LAB, _t(20)))


def test_a_long_lab_keeps_the_current_step_whole_and_earlier_steps_as_a_digest(client):
    _, sid = _session(client)
    for i in range(50):  # step 1: a long conversation, 10:00 .. 10:24
        _say(sid, _t(i // 2, (i % 2) * 30), "user" if i % 2 == 0 else "assistant", f"Qold{i}")
    _finish_step_1(sid)
    for i in range(5):   # step 2, after 10:30
        _say(sid, _t(40 + i), "user" if i % 2 == 0 else "assistant", f"Qnow{i}")
    ctx = memory.step_context(sid)
    assert ctx["step"] == "A2"
    d = ctx["digest"]
    assert "Step A2 of 3: Run it." in d
    assert "- A1 (Pull an image): done; its output lacked: the version" in d
    assert "25 question(s) asked" in d and "“Qold0”" in d
    assert "quiz “What does pull do?” answered “It downloads the layers of the image.” (2/2)" in d
    assert "the lecturer sent: solution" in d
    contents = [m["content"] for m in ctx["messages"]]
    # The last few messages before the step, then the whole step.
    assert contents[:6] == [f"Qold{i}" for i in range(44, 50)]
    assert contents[6:] == [f"Qnow{i}" for i in range(5)]
    text = memory.session_transcript(sid)
    assert "## Earlier steps" in text and "Qnow4" in text and "Qold3\n" not in text


def test_a_lab_without_steps_keeps_the_last_messages(client):
    _, sid = _session(client, "ex3-mcalc")
    for i in range(50):
        _say(sid, _t(i // 2, (i % 2) * 30), "user", f"message {i}")
    assert memory.step_context(sid) is None
    lines = memory.session_transcript(sid).splitlines()
    assert len(lines) == 40 and lines[0] == "[user] message 10" and lines[-1] == "[user] message 49"


def test_a_very_long_step_keeps_its_latest_messages_and_says_so(client):
    _, sid = _session(client)
    for i in range(130):
        _say(sid, f"2026-01-01 11:{i // 60:02d}:{i % 60:02d}", "user", f"m{i}")
    ctx = memory.step_context(sid)
    assert len(ctx["messages"]) == memory.STEP_KEEP and ctx["messages"][-1]["content"] == "m129"
    assert "(10 earlier messages of this step are left out.)" in ctx["digest"]


def test_a_long_paste_keeps_its_head_and_its_tail(client):
    _, sid = _session(client)
    _say(sid, _t(1), "user", "HEAD " + "x" * 5000 + " TAIL")
    content = memory.step_context(sid)["messages"][0]["content"]
    assert content.startswith("HEAD") and content.endswith("TAIL") and "[…]" in content
    assert len(content) <= memory.BODY_MAX + 10


def test_a_step_out_of_the_path_and_a_skipped_step_are_named(client):
    _, sid = _session(client)
    with db.conn() as c:
        c.execute("INSERT INTO step_checks (session_id, step, answer, status, delivered, decided_at, forced) "
                  "VALUES (?, 1, '', 'skipped', 1, ?, 1)", (sid, _t(5)))
    d = memory.step_context(sid)["digest"]
    assert "- A1 (Pull an image): the lecturer moved the student past it." in d


def test_the_direct_chat_sends_the_digest_and_the_steps_conversation(client, monkeypatch):
    h, sid = _session(client)
    for i in range(30):
        _say(sid, _t(i // 2, (i % 2) * 30), "user", f"Qprev{i}")
    _finish_step_1(sid)
    _say(sid, _t(40), "user", "Qstep2")
    seen = {}

    async def fake(system_prompt, messages, timeout=60.0):
        seen["system"], seen["messages"] = system_prompt, messages
        yield "an answer"

    monkeypatch.setattr(student_llm, "stream_chat", fake)
    r = client.post("/api/ask", headers=h, json={"session_id": sid, "message": "and now?"})
    assert r.status_code == 200, r.text
    assert "## Earlier steps" in seen["system"] and "- A1 (Pull an image): done" in seen["system"]
    contents = [m["content"] for m in seen["messages"]]
    assert contents[-2:] == ["Qstep2", "and now?"]
    assert "Qprev0" not in contents and "Qprev29" in contents   # the last few before the step only


def test_after_a_restart_the_memory_starts_there(client):
    _, sid = _session(client)
    _say(sid, _t(1), "user", "Qbefore")
    _finish_step_1(sid)
    from backend import transcript
    transcript.record(sid, "system", "back to the beginning", kind="restart", step=1, origin="server")
    with db.conn() as c:
        c.execute("UPDATE step_checks SET status = 'reset' WHERE session_id = ?", (sid,))
    ctx = memory.step_context(sid)
    assert ctx["step"] == "A1" and ctx["messages"] == [] and "Earlier steps" not in ctx["digest"]
    assert "Qbefore" not in memory.session_transcript(sid)


def test_an_exam_never_tells_the_student_an_outcome_or_a_grade(client, monkeypatch):
    """In an exam the student is never told whether an output passed, nor a grade: the digest of the
    direct chat and the drafts says only that the output was recorded, and quotes the answer without
    its grade. The lecturer's own use (the reviewer) still gets it all."""
    exercises._LOADED[LAB]["exam"] = True
    try:
        h, sid = _session(client)
        _finish_step_1(sid)          # its output lacked the version; its quiz graded 2/2
        with db.conn() as c:
            c.execute("UPDATE probes SET auto_grade = 0 WHERE session_id = ?", (sid,))
        d = memory.step_context(sid)["digest"]
        assert "- A1 (Pull an image): done (its output was recorded)" in d
        assert "answered “It downloads the layers of the image.”" in d
        for leak in ("lacked", "passed the checks", "/2"):
            assert leak not in d and leak not in memory.session_transcript(sid)
        full = memory.step_context(sid, lecturer=True)["digest"]
        assert "its output lacked: the version" in full and "(0/2)" in full
        seen = {}

        async def fake(system_prompt, messages, timeout=60.0):
            seen["system"] = system_prompt
            yield "an answer"

        monkeypatch.setattr(student_llm, "stream_chat", fake)
        assert client.post("/api/ask", headers=h, json={"session_id": sid, "message": "did A1 work?"}).status_code == 200
        for leak in ("lacked", "passed the checks", "/2"):
            assert leak not in seen["system"]
    finally:
        exercises._LOADED[LAB].pop("exam", None)

"""The answers of the review queue in two lengths: a hint and a direct answer, each a
short and a long text written in one model call. The lecturer sends either one, or both
in one message. A hint holds back what the exercise's notes hold back; a direct answer
says it, since the lecturer reads it first."""
import asyncio
import os
import tempfile
import threading
import time

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-pair-tests")

import pytest
from fastapi.testclient import TestClient

from backend import db, exercises, student_llm, switches
from backend.agents import llm as agent_llm
from backend.agents import tutor
from backend.agents.schemas import Answer, AnswerPair
from backend.main import app
from backend.routes import ask as ask_mod
from backend.routes import review as review_mod

DEFAULT = ["nudge", "direct", "direct_long"]
BOTH_PAIRS = ["nudge", "nudge_long", "direct", "direct_long"]
SETTINGS = "('review_mode', 'review_slots', 'review_direct_by', 'review_best_level', 'switch_short_answers')"


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as tc:
        exercises.set_active("ex3-mcalc")
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Pair Teacher', 'PAIR-T', 'teacher')")
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Pair Student', 'PAIR-S', 'student')")
        yield tc
        with db.conn() as c:  # other test files empty pending_reviews, which these rows point at
            c.execute("DELETE FROM review_answers")
            c.execute("DELETE FROM sent_answers")


@pytest.fixture(autouse=True)
def clean(client, monkeypatch):
    monkeypatch.setattr(ask_mod, "REVIEW_TIMEOUT_SECONDS", 15)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(student_llm, "BEST_MODEL", "claude-opus-5-5")
    monkeypatch.setattr(agent_llm, "default_model_name", lambda: "fake")
    with db.conn() as c:
        c.execute(f"DELETE FROM system_settings WHERE key IN {SETTINGS}")
    review_mod._set_setting("review_mode", "on")
    yield
    with db.conn() as c:
        c.execute(f"DELETE FROM system_settings WHERE key IN {SETTINGS}")


@pytest.fixture()
def calls(monkeypatch):
    """A fake tutor. `calls` holds one (kind of call, level, model) for each model call."""
    class Calls(list):
        fail: set = set()

    log = Calls()
    log.fail = set()

    async def single(system_prompt, session_id, question, level, course="", model=None, translate_to=None, extends=None):
        log.append(("one", level, model, extends) if extends else ("one", level, model))
        return {"en": f"{level} en", "he": f"{level} he", "model": model or "fake", "question_lang": "en",
                "question_translation": ""}

    async def pair(system_prompt, session_id, question, level, course="", model=None, translate_to=None):
        log.append(("pair", level, model))
        if level in log.fail:
            raise RuntimeError("broken")
        return {"short": {"en": f"{level} short en", "he": f"{level} short he"},
                "long": {"en": f"{level} long en", "he": f"{level} long he"},
                "model": model or "fake", "question_lang": "en", "question_translation": ""}

    monkeypatch.setattr(tutor, "draft", single)
    monkeypatch.setattr(tutor, "draft_pair", pair)
    return log


def _login(tc, code):
    return {"Authorization": f"Bearer {tc.post('/api/login', json={'code': code, 'password': code}).json()['token']}"}


@pytest.fixture()
def teacher(client):
    return _login(client, "PAIR-T")


@pytest.fixture()
def asked(client, teacher):
    """ask(question) -> (the question on the desk once `n` answers finished, the student's reply)."""
    review_mod.set_slots(BOTH_PAIRS)
    h = _login(client, "PAIR-S")
    sid = client.post("/api/sessions", json={"exercise_id": "ex3-mcalc"}, headers=h).json()["session_id"]

    def ask(question, n=4):
        box = {}
        t = threading.Thread(target=lambda: box.update(r=client.post(
            "/api/ask", headers=h, json={"session_id": sid, "message": question})), daemon=True)
        t.start()

        def reply():
            t.join(10)
            return box["r"].text

        end = time.time() + 10
        while time.time() < end:
            found = [r for r in client.get("/api/reviews/pending", headers=teacher).json()
                     if r["session_id"] == sid and r["question"] == question]
            if found and len(found[0]["answers"]) >= n:
                return found[0], reply
            time.sleep(0.05)
        raise AssertionError("the answers didn't arrive")
    return ask


def _send(tc, th, rid, **body):
    r = tc.post(f"/api/reviews/{rid}/select", headers=th, json={"lang": "en", **body})
    assert r.status_code == 200, r.text
    return r.json()


def _on_card(tc, th, rid):
    end = time.time() + 10
    while time.time() < end:
        item = next(r for r in tc.get("/api/reviews/pending", headers=th).json() if r["id"] == rid)
        if not item["drafting"]:
            return item
        time.sleep(0.05)
    raise AssertionError("still drafting")


def test_two_direct_answers_and_a_hint_and_the_rest_only_when_asked(client, teacher, asked, calls):
    with db.conn() as c:
        c.execute("DELETE FROM system_settings WHERE key = 'review_slots'")
    item, reply = asked("what now?", n=3)
    time.sleep(0.3)  # nothing else is being written
    item = _on_card(client, teacher, item["id"])
    assert sorted(a["slot"] for a in item["answers"]) == ["direct", "direct_long", "nudge"]
    assert sorted(calls) == [("one", "nudge", None), ("pair", "direct", "claude-opus-5-5")]
    # Each button drafts its own answer, and leaves the ones on the card as they were.
    # The long hint goes on from the short one on the card.
    for slot, call in (("nudge_long", ("one", "nudge_long", None, "nudge en")), ("full", ("one", "full", None))):
        calls.clear()
        r = client.post(f"/api/reviews/{item['id']}/regenerate", headers=teacher, json={"slots": [slot]})
        assert r.status_code == 200, r.text
        now = _on_card(client, teacher, item["id"])
        assert calls == [call]
        assert next(a for a in now["answers"] if a["slot"] == slot)["status"] == "ready"
        assert {"direct short en", "direct long en", "nudge en"} <= {a["text_en"] for a in now["answers"]}
    _send(client, teacher, item["id"], chosen="nudge_long")
    assert "nudge_long en" in reply()


def test_four_answers_from_two_calls(client, teacher, asked, calls):
    item, reply = asked("why does it fail?")
    assert sorted(calls) == [("pair", "direct", "claude-opus-5-5"), ("pair", "nudge", None)]
    got = {a["slot"]: (a["level"], a["text_en"], a["text_he"], a["model"]) for a in item["answers"]}
    assert got == {
        "nudge": ("nudge", "nudge short en", "nudge short he", "fake"),
        "nudge_long": ("nudge", "nudge long en", "nudge long he", "fake"),
        "direct": ("direct", "direct short en", "direct short he", "claude-opus-5-5"),
        "direct_long": ("direct", "direct long en", "direct long he", "claude-opus-5-5")}
    out = _send(client, teacher, item["id"], chosen="direct_long")
    assert out["chosen"] == "direct_long" and "direct long en" in reply()


def test_a_short_and_a_long_answer_in_one_message(client, teacher, asked, calls, monkeypatch):
    saved = []
    monkeypatch.setattr(review_mod.bank, "save_answer", lambda *a, **k: saved.append(a))
    item, reply = asked("how do I fix it?")
    out = _send(client, teacher, item["id"], chosen="nudge", text="my short hint", also="nudge_long",
                save_to_bank=True)
    assert out["chosen"] == "nudge+nudge_long" and out["saved_to_bank"] is True
    text = reply()
    assert text.index("my short hint") < text.index("**In more detail**") < text.index("nudge long en")
    with db.conn() as c:
        row = c.execute("SELECT chosen_level, chosen_slot, final_text FROM pending_reviews WHERE id = ?",
                        (item["id"],)).fetchone()
        kept = c.execute("SELECT body, answer_level, model FROM messages WHERE role = 'assistant' ORDER BY id DESC "
                         "LIMIT 1").fetchone()
    assert (row["chosen_level"], row["chosen_slot"]) == ("nudge", "nudge+nudge_long")
    assert kept["body"] == row["final_text"] and (kept["answer_level"], kept["model"]) == ("nudge", "fake")
    # The bank has no lengths: what was sent is kept as its most helpful hint.
    assert [(a[2], a[4]) for a in saved] == [("more", row["final_text"])]


def test_both_in_hebrew_have_a_hebrew_heading(client, teacher, asked, calls):
    item, reply = asked("איך מתקנים את זה?")
    _send(client, teacher, item["id"], chosen="direct", also="direct_long", lang="he")
    assert "direct short he\n\n**הסבר מורחב**\n\ndirect long he" in reply()


def test_the_second_answer_is_checked(client, teacher, asked, calls):
    item, _ = asked("and this?")
    for body in ({"chosen": "nudge", "also": "nudge"}, {"chosen": "nudge", "also": "loud"}):
        assert client.post(f"/api/reviews/{item['id']}/select", headers=teacher, json=body).status_code == 422
    # One that wasn't drafted.
    assert client.post(f"/api/reviews/{item['id']}/select", headers=teacher,
                       json={"chosen": "nudge", "also": "more"}).status_code == 404
    _send(client, teacher, item["id"], chosen="own", text="done")


def test_the_full_answer_as_the_second_one_is_flagged_and_not_saved(client, teacher, asked, calls, monkeypatch):
    saved = []
    monkeypatch.setattr(review_mod.bank, "save_answer", lambda *a, **k: saved.append(a))
    review_mod.set_slots(["nudge", "full"])
    item, _ = asked("just give it to me", n=2)
    assert sorted(calls) == [("one", "full", None), ("one", "nudge", None)]  # one half of a pair: a call of its own
    out = _send(client, teacher, item["id"], chosen="nudge", also="full", save_to_bank=True)
    assert out["saved_to_bank"] is False and saved == []
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM sent_answers WHERE question = 'just give it to me'").fetchone()[0] == 1


def test_a_pair_that_failed_is_tried_again_in_one_call(client, teacher, asked, calls):
    calls.fail.add("direct")
    item, reply = asked("broken?")
    assert sorted(a["slot"] for a in item["answers"] if a["status"] == "failed") == ["direct", "direct_long"]
    calls.fail.clear()
    calls.clear()
    assert client.post(f"/api/reviews/{item['id']}/regenerate", headers=teacher, json={}).status_code == 200
    end = time.time() + 10
    while time.time() < end:
        now = next(r for r in client.get("/api/reviews/pending", headers=teacher).json() if r["id"] == item["id"])
        if not now["drafting"]:
            break
        time.sleep(0.05)
    assert [a["status"] for a in now["answers"]] == ["ready"] * 4
    assert calls == [("pair", "direct", "claude-opus-5-5")]
    # With a stronger model: every answer on the card, still two calls.
    calls.clear()
    client.post(f"/api/reviews/{item['id']}/regenerate", headers=teacher, json={"model": "strong"})
    time.sleep(0.5)
    assert sorted(calls) == [("pair", "direct", student_llm.STRONG_MODEL), ("pair", "nudge", student_llm.STRONG_MODEL)]
    _send(client, teacher, item["id"], chosen="own", text="done")
    reply()


def test_who_writes_the_direct_answers_is_a_setting(client, teacher):
    cfg = client.get("/api/reviews/config", headers=teacher).json()
    assert cfg["slots"] == DEFAULT and cfg["direct_by"] == "best" and cfg["default_label"]
    assert client.post("/api/reviews/config", headers=teacher, json={"direct_by": "default"}).json()["direct_by"] == "default"
    assert {x["model"] for x in review_mod.plan_slots()} == {None}


# --- what the model is told ---------------------------------------------------------------------

def _task(level, pair=False):
    return tutor._build_crew("SYS", "T", "Q", level, pair=pair).tasks[0]


def test_a_direct_answer_isnt_held_back_and_a_hint_is():
    for text in (_task("direct", True), _task("direct"), _task("direct_long")):
        assert "decides which one this student gets" in text.description
        assert "no answer to a question the student still has to answer" in text.description
    for text in (_task("nudge", True), _task("nudge"), _task("nudge_long")):
        assert "stays out of a hint" in text.description
        assert "decides which one this student gets" not in text.description
    # The other levels are as they were.
    assert "WHO READS THIS FIRST" not in _task("more").description


def test_the_lengths_hold_also_with_short_answers_on():
    switches.set_many({"short_answers": True})
    try:
        pair = _task("direct", True)
        assert switches.SHORT_RULE not in pair.description and "150 to 250 words" in pair.description
        assert "replace any other rule about length" in pair.description
        assert switches.SHORT_RULE in _task("more").description
    finally:
        switches.set_many({"short_answers": False})


def test_a_pair_comes_back_as_two_texts(monkeypatch):
    assert _task("nudge", True).output_pydantic is AnswerPair and _task("nudge_long").output_pydantic is Answer

    class Crew:
        def kickoff(self):
            return type("R", (), {"pydantic": AnswerPair(short_en="s", short_he="ק", long_en="l", long_he="א")})

    monkeypatch.setattr(tutor, "_build_crew", lambda *a, **k: Crew())
    monkeypatch.setattr(tutor, "session_transcript", lambda sid: "")
    out = asyncio.run(tutor.draft_pair("p", "sid", "q", "nudge", model="m"))
    assert out["short"] == {"en": "s", "he": "ק"} and out["long"] == {"en": "l", "he": "א"} and out["model"] == "m"
    with pytest.raises(ValueError):
        tutor._rules_for("more", pair=True)

"""What the lecturer's switches (backend/switches.py) change in the student chat
(student_app/app.py): the "My question" and "Explain simply" buttons, the seconds to
take an answer back, completing a partly right answer, the card after a break, and
English kept in its place inside a Hebrew line (student_app/bidi.py)."""
import asyncio
import datetime
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "student_app"))

import bidi  # noqa: E402
import chat_texts  # noqa: E402


def _t(key, **values):
    return chat_texts.text(key, "en", **values)


class _Reply:
    def __init__(self, body, status=200):
        self._body, self.status_code, self.text, self.headers = body, status, str(body), {}

    def json(self):
        return self._body


class _Stream(_Reply):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def aread(self):
        return b""

    async def aiter_text(self):
        yield self._body


@pytest.fixture
def chat(monkeypatch):
    """app.py with the server and the browser replaced. `replies`: path ending -> what
    the server answers; `sent`: what was posted to it; `shown`: the messages on screen."""
    spec = importlib.util.spec_from_file_location("reins_student_chat_switches", ROOT / "student_app" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    store = {"session_id": "s", "token": "t", "paced": True, "lang": "en", "lock": asyncio.Lock(), "switches": {},
             "history": True}
    c = SimpleNamespace(app=app, store=store, replies={}, sent=[], shown=[], recorded=[], asked=[], commands=[],
                        windows=[], removed=[])

    class Action:
        def __init__(self, name, payload, label=""):
            self.name, self.payload, self.label = name, payload, label

        async def remove(self):
            c.removed.append(self.name)

        async def send(self, for_id=None):
            c.shown.append(("action", self.name))

    class Message:
        id = "m"

        def __init__(self, content="", actions=None, author=None, type=None, elements=None):
            self.content, self.actions = content, actions or []

        async def send(self):
            if self.content:
                c.shown.append(self.content)
            c.last = self
            return self

        async def update(self):
            c.shown.append(self.content)

        async def remove(self):
            c.removed.append(self.content)

        async def stream_token(self, token):
            self.content += token

    async def done():
        pass

    async def set_commands(commands):
        c.commands[:] = [x["id"] for x in commands]

    async def window(data):
        c.windows.append(data)

    monkeypatch.setattr(app, "cl", SimpleNamespace(
        Action=Action, Message=Message, send_window_message=window,
        context=SimpleNamespace(emitter=SimpleNamespace(task_end=done, set_commands=set_commands)),
        user_session=SimpleNamespace(get=lambda k, d=None: store.get(k, d), set=store.__setitem__)))
    monkeypatch.setattr(app, "_lang", lambda: "en")

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def _find(self, url):
            return next((v for k, v in c.replies.items() if k in url), _Reply({}, 404))

        async def get(self, url, **_):
            return self._find(url)

        async def post(self, url, json=None, **_):
            c.sent.append((url.split("/api/")[1], json))
            return self._find(url)

        def stream(self, method, url, json=None, **_):
            c.sent.append((url.split("/api/")[1], json))
            return self._find(url)

    async def record(*entries):
        c.recorded.extend(entries)

    async def ask(text):
        c.asked.append(text)

    async def nothing(*_, **__):
        return None

    monkeypatch.setattr(app.httpx, "AsyncClient", Client)
    for name, fake in {"_record": record, "_show_state": nothing, "_remind_probe": nothing}.items():
        monkeypatch.setattr(app, name, fake)
    c.real_ask = app._ask
    monkeypatch.setattr(app, "_ask", ask)
    return c


def _on(chat, *names):
    chat.store["switches"] = {n: True for n in names}


def _send(chat, text, command=None):
    asyncio.run(chat.app.on_message(SimpleNamespace(content=text, command=command)))


def _posted(chat, path):
    return [body for p, body in chat.sent if p == path]


# --- the buttons under the message box --------------------------------------------------------

def test_the_buttons_follow_the_switches(chat):
    chat.replies["chat-switches"] = _Reply({"question_button": True, "explain_simply": True, "sheet_panel": True})
    chat.replies["/sheet/"] = _Reply({"html": "<p>x</p>", "title": "T", "lang": "en"})
    asyncio.run(chat.app._load_switches())
    assert chat.commands == ["My question", "Explain simply", "My work"]
    assert chat.windows == [{"reins": "sheet", "html": "<p>x</p>", "title": "T", "lang": "en"}]
    asyncio.run(chat.app._load_switches())  # nothing changed: nothing is sent again
    assert len(chat.windows) == 1
    chat.replies["chat-switches"] = _Reply({"question_button": False, "explain_simply": False, "sheet_panel": False})
    asyncio.run(chat.app._load_switches())
    assert chat.commands == ["My work"] and chat.windows[-1]["html"] == ""


def test_with_everything_off_only_my_work_is_there(chat):
    chat.replies["chat-switches"] = _Reply({"question_button": False})
    asyncio.run(chat.app._load_switches())
    assert chat.commands == ["My work"] and chat.windows == []


def test_my_question_is_a_question_whatever_the_chat_waited_for(chat):
    chat.store.update(probe_shown=7, awaiting_output=2)
    _send(chat, "8080", command="My question")
    assert chat.asked == ["8080"] and chat.sent == []
    assert chat.store["awaiting_output"] == 2  # the next message is still the step's output


def test_explain_simply_is_never_recorded(chat):
    chat.replies["explain"] = _Stream("A port is a door.")
    _send(chat, "port mapping", command="Explain simply")
    assert _posted(chat, "explain") == [{"session_id": "s", "concept": "port mapping"}]
    assert chat.recorded == [] and chat.asked == []
    assert chat.shown[-1] == f"{_t('explain_label')}\n\nA port is a door.\n\n{_t('explain_private')}"


def test_explain_simply_with_nothing_written_says_what_to_do(chat):
    _send(chat, "", command="Explain simply")
    assert chat.sent == [] and chat.shown == [_t("explain_what")]


# --- taking an answer back --------------------------------------------------------------------------

PROBE = {"id": 7, "body": "Why?"}


def _answering(chat, *switches):
    _on(chat, *switches)
    chat.store["probe_shown"] = 7
    chat.replies["probes/classify"] = _Reply({"kind": "answer", "probe": PROBE})
    chat.replies["probes/answer"] = _Reply({"auto_grade": 2, "why": "ok", "review": False})
    chat.replies["probes/pending"] = _Reply([])


@pytest.mark.parametrize("click, answered, asked", [("cancel", 0, []), ("question", 0, ["hello"]), (None, 1, [])])
def test_an_answer_can_be_taken_back_before_it_is_sent(chat, monkeypatch, click, answered, asked):
    _answering(chat, "question_button")
    monkeypatch.setattr(chat.app, "UNDO_SECONDS", 0.2)

    async def run():
        task = asyncio.ensure_future(chat.app.on_message(SimpleNamespace(content="hello", command=None)))
        await asyncio.sleep(0.05)
        assert _posted(chat, "probes/answer") == []  # not sent yet
        if click:
            await chat.app.on_hold(SimpleNamespace(payload={"value": click}))
        await task
    asyncio.run(run())
    assert len(_posted(chat, "probes/answer")) == answered and chat.asked == asked
    assert chat.store["held_answer"] is None
    assert _t("sending_answer", seconds=0.2) in chat.removed


def test_without_the_switch_the_answer_goes_at_once(chat):
    _answering(chat)
    _send(chat, "hello")
    assert _posted(chat, "probes/answer") == [{"probe_id": 7, "answer": "hello", "keep_first": False}]
    # (The "working on it" block, _Progress, says how long the check took: not a countdown.)
    assert not any("seconds" in str(x) and not str(x).startswith(("⚙️", "☑️")) for x in chat.shown)


def test_a_second_message_sends_the_held_answer_first(chat, monkeypatch):
    _answering(chat, "question_button")
    monkeypatch.setattr(chat.app, "UNDO_SECONDS", 5)

    async def run():
        first = asyncio.ensure_future(chat.app.on_message(SimpleNamespace(content="one", command=None)))
        await asyncio.sleep(0.05)
        await asyncio.wait_for(chat.app.on_message(SimpleNamespace(content="two", command="My question")), 2)
        assert first.done()
    asyncio.run(run())
    assert [b["answer"] for b in _posted(chat, "probes/answer")] == ["one"] and chat.asked == ["two"]


# --- completing a partly right answer -------------------------------------------------------------------

def test_what_is_missing_is_said_and_the_answer_can_stay(chat):
    _answering(chat, "fair_grading")
    chat.replies["probes/answer"] = _Reply({"auto_grade": None, "why": None, "review": False, "missing": "why"})
    _send(chat, "8080")
    assert chat.shown[-1] == _t("answer_add", missing='"why"') and [a.name for a in chat.last.actions] == ["keep_answer"]
    chat.replies["probes/answer"] = _Reply({"auto_grade": 1, "why": "no reason", "review": False})
    asyncio.run(chat.app.on_keep_answer(SimpleNamespace(payload={"probe": 7})))
    assert _posted(chat, "probes/answer")[-1] == {"probe_id": 7, "answer": "", "keep_first": True}
    assert chat.removed.count("keep_answer") == 1


def test_a_question_says_how_many_parts_it_has(chat):
    assert _t("quiz_parts", n=2) in chat.app._probe_text({**PROBE, "parts": 2})
    assert "parts" not in chat.app._probe_text({**PROBE, "parts": 0})


# --- a short answer, explained more -----------------------------------------------------------------------

@pytest.mark.parametrize("on, buttons", [(True, 1), (False, 0)])
def test_a_short_answer_has_explain_more(chat, on, buttons):
    _on(chat, *(["short_answers"] if on else []))
    reply = _Stream("Use -p.")
    reply.headers = {"X-Reins-Answer": "1"}
    chat.replies["ask"] = reply
    asyncio.run(chat.real_ask("how"))
    assert chat.shown.count(("action", "explain_more")) == buttons


# --- back after a break --------------------------------------------------------------------------------------

def _at(**ago):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**ago)).strftime("%Y-%m-%d %H:%M:%S")


STATE = {"open": True, "step": {"n": 2, "label": "B5", "title": "Probe", "resume": ""}}


@pytest.mark.parametrize("ago, resume, workspace, says", [
    ({"minutes": 10}, "", "codespace", None),
    ({"days": 3}, "", "codespace", "resume_codespace"),
    ({"days": 3}, "", None, "resume_other"),
    ({"days": 3}, "Run `docker start web`.", "codespace", "Run `docker start web`."),
])
def test_the_card_after_a_break(chat, ago, resume, workspace, says):
    _on(chat, "resume_card")
    chat.store["exercise"] = {"workspace": workspace}
    st = {"open": True, "step": {**STATE["step"], "resume": resume}}
    asyncio.run(chat.app._resume_card([{"created_at": _at(**ago)}], st))
    if says is None:
        assert chat.shown == []
        return
    how = _t(says) if says.startswith("resume_") else says
    assert chat.shown == [_t("resume_card", ago=_t("ago_days", n=3), label="B5", title="Probe", how=how)]
    assert chat.recorded == []


def test_no_card_without_the_switch(chat):
    asyncio.run(chat.app._resume_card([{"created_at": _at(days=3)}], STATE))
    assert chat.shown == []


# --- English inside a Hebrew line --------------------------------------------------------------------------------

def _seen(text):
    return bidi.isolate(text).replace(bidi.LRI, "<").replace(bidi.PDI, ">")


@pytest.mark.parametrize("text, seen", [
    ("הריצו docker run -p 8080:80 ואז בדקו", "הריצו <docker run -p 8080:80> ואז בדקו"),
    ("ב־C++ וב־Python 3.12.", "ב־<C++> וב־<Python 3.12>."),
    ("**Done** בוצע, _Docker_ רץ", "**<Done>** בוצע, _<Docker>_ רץ"),
    ("| שם | Image name | my_file.py |", "| שם | <Image name> | <my_file.py> |"),
    ("### שלב B3 · בנייה", "### שלב <B3> · בנייה"),
])
def test_english_runs_are_isolated(text, seen):
    assert _seen(text) == seen


@pytest.mark.parametrize("text", [
    "הריצו `docker ps -a` עכשיו",                        # code: what is copied holds nothing invisible
    "טקסט\n```\nדוגמה docker run\n```",
    "ראו [כאן](https://example.com/a) או https://example.com/b",
    "No Hebrew here: C++ and docker run",
    "רק עברית.", "",
])
def test_code_links_and_plain_lines_stay_as_they_are(text):
    assert bidi.isolate(text) == text


def test_isolating_twice_changes_nothing():
    once = bidi.isolate("הריצו docker run עכשיו")
    assert bidi.isolate(once) == once


def test_what_is_recorded_is_what_was_written(chat):
    _on(chat, "mixed_text")
    asyncio.run(chat.app._say("הריצו docker run עכשיו"))
    assert bidi.LRI in chat.shown[0] and chat.recorded[0]["content"] == "הריצו docker run עכשיו"

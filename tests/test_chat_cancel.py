"""The student chat's "a question, or your answer?" (student_app/app.py): its last
button cancels a message that was sent by mistake. A cancelled message goes
nowhere: not to the tutor, not as the step's output, not as an answer."""
import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "student_app"))

import chat_texts  # noqa: E402


class _Reply:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def chat(monkeypatch):
    """app.py with the server and the browser replaced: `reply` is what the
    server says the message is, `click` the button the student presses."""
    spec = importlib.util.spec_from_file_location("reins_student_chat_cancel", ROOT / "student_app" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    store = {"session_id": "s", "token": "t", "paced": True, "lang": "en", "lock": asyncio.Lock()}
    c = SimpleNamespace(app=app, store=store, reply={}, click=None, offered=[], said=[], recorded=[],
                        asked=[], finished=[], answered=[])
    monkeypatch.setattr(app, "cl", SimpleNamespace(
        user_session=SimpleNamespace(get=lambda k, d=None: store.get(k, d), set=store.__setitem__)))
    monkeypatch.setattr(app, "_lang", lambda: "en")

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, **_):
            return _Reply(c.reply)

    async def pick(question, options, about=""):
        c.offered.append([value for value, _ in options])
        return c.click

    async def say(text, kind="text", step=None, actions=None, record=True):
        c.said.append(text)

    async def record(*entries):
        c.recorded.extend(entries)

    async def state():
        return {"open": True, "step": {"n": 2, "label": "B", "needs_output": True}}

    async def post_finish(n, output):
        c.finished.append((n, output))

    async def ask(text):
        c.asked.append(text)

    async def answer(probe, text):
        c.answered.append(text)

    async def nothing(*_, **__):
        return None

    monkeypatch.setattr(app.httpx, "AsyncClient", Client)
    for name, fake in {"_pick": pick, "_say": say, "_record": record, "_get_state": state,
                       "_post_finish": post_finish, "_after_finish": nothing, "_ask": ask,
                       "_answer_probe": answer, "_ask_pending_probes": nothing, "_show_state": nothing,
                       "_remind_probe": nothing}.items():
        monkeypatch.setattr(app, name, fake)
    return c


MAYBE_STEP = {"kind": "maybe", "step": 2, "label": "B", "needs_output": True}
MAYBE_ANSWER = {"kind": "maybe", "probe": {"id": 7, "body": "Why?"}}


def _send(chat, text):
    asyncio.run(chat.app.on_message(SimpleNamespace(content=text, command=None)))


def test_the_step_question_offers_cancel_last_and_cancel_sends_nothing(chat):
    chat.reply, chat.click = MAYBE_STEP, "cancel"
    _send(chat, "oops")
    assert chat.offered == [["answer", "question", "cancel"]]
    assert (chat.asked, chat.finished, chat.answered) == ([], [], [])
    assert chat.said == [chat_texts.text("cancelled", "en")]
    # The lecturer still sees in the transcript what happened.
    assert [e["content"] for e in chat.recorded] == [
        "oops", chat_texts.text("maybe_step_q", "en", label="B"), chat_texts.text("opt_cancel", "en")]


def test_cancel_on_an_open_question_keeps_it_open_and_saves_no_answer(chat):
    chat.store["probe_shown"] = 7
    chat.reply, chat.click = MAYBE_ANSWER, "cancel"
    _send(chat, "oops")
    assert chat.offered == [["answer", "question", "cancel"]]
    assert (chat.asked, chat.finished, chat.answered) == ([], [], [])
    assert chat.said == [chat_texts.text("cancelled_answer", "en")]
    assert chat.store["probe_shown"] == 7


@pytest.mark.parametrize("click, asked, finished", [
    ("question", ["hello"], []),
    ("answer", [], [(2, "hello")]),
    (None, ["hello"], []),  # nothing chosen in time: a question, as before
])
def test_the_other_choices_for_a_step_work_as_before(chat, click, asked, finished):
    chat.reply, chat.click = MAYBE_STEP, click
    _send(chat, "hello")
    assert (chat.asked, chat.finished) == (asked, finished)


@pytest.mark.parametrize("click, asked, answered", [("question", ["hello"], []), ("answer", [], ["hello"])])
def test_the_other_choices_for_an_open_question_work_as_before(chat, click, asked, answered):
    chat.store["probe_shown"] = 7
    chat.reply, chat.click = MAYBE_ANSWER, click
    _send(chat, "hello")
    assert (chat.asked, chat.answered) == (asked, answered)

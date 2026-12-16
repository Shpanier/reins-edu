"""The student chat's "a question, or your answer?" (student_app/app.py): its last
button cancels a message that was sent by mistake. A cancelled message goes
nowhere: not to the tutor, not as the step's output, not as an answer. The
request to paste a step's output, after "Done", has the button too."""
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
                        asked=[], finished=[], answered=[], buttons=[])
    class Action:
        def __init__(self, name, payload, label=""):
            self.name, self.payload, self.label, self.removed = name, payload, label, False

        async def remove(self):
            self.removed = True

    monkeypatch.setattr(app, "cl", SimpleNamespace(
        Action=Action,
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
        c.buttons.extend(actions or [])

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


# --- after "Done": the chat waits for the step's output ---

def _done(chat):
    """Click "Done" under step 2; the request to paste its output, with its button."""
    chat.store["labels"] = {2: "B"}
    asyncio.run(chat.app._finish(2))
    assert chat.store["awaiting_output"] == 2
    button = chat.buttons[-1]
    assert (button.name, button.label) == ("cancel_paste", chat_texts.text("opt_cancel", "en"))
    chat.said.clear()
    return button


def test_done_clicked_by_mistake_can_be_cancelled(chat):
    button = _done(chat)
    asyncio.run(chat.app.on_cancel_paste(button))
    assert button.removed and chat.store["awaiting_output"] is None
    assert chat.said == [chat_texts.text("cancelled_done", "en", label="B")]
    assert (chat.asked, chat.finished) == ([], [])
    # The next message is an ordinary one again, not the step's output.
    chat.reply = {"kind": "question"}
    _send(chat, "how do I start?")
    assert (chat.asked, chat.finished) == (["how do I start?"], [])


def test_output_after_done_is_sent_at_once_as_before(chat):
    button = _done(chat)
    chat.reply = {**MAYBE_STEP, "reads_like_question": False}
    _send(chat, "$ docker ps\nCONTAINER ID   IMAGE")
    assert chat.offered == [] and button.removed
    assert chat.finished == [(2, "$ docker ps\nCONTAINER ID   IMAGE")]
    assert [e["kind"] for e in chat.recorded if e["author"] == "student"] == ["output"]


@pytest.mark.parametrize("click, asked, finished, said", [
    ("question", ["what is this ?"], [], []),
    ("answer", [], [(2, "what is this ?")], []),
    ("cancel", [], [], ["cancelled_done"]),
])
def test_a_question_after_done_is_not_taken_for_the_output(chat, click, asked, finished, said):
    button = _done(chat)
    chat.reply, chat.click = {**MAYBE_STEP, "reads_like_question": True}, click
    _send(chat, "what is this ?")
    assert chat.offered == [["answer", "question", "cancel"]] and button.removed
    assert (chat.asked, chat.finished) == (asked, finished)
    assert chat.said == [chat_texts.text(k, "en", label="B") for k in said]
    assert chat.store["awaiting_output"] is None


def test_without_the_server_the_message_after_done_is_the_output_as_before(chat, monkeypatch):
    _done(chat)

    async def nobody(_):
        return None

    monkeypatch.setattr(chat.app, "_detect", nobody)
    _send(chat, "what is this ?")
    assert chat.offered == [] and chat.finished == [(2, "what is this ?")]


def test_a_button_left_from_before_changes_nothing(chat):
    button = _done(chat)
    chat.store["awaiting_output"] = None  # the teacher moved the student meanwhile
    asyncio.run(chat.app.on_cancel_paste(button))
    assert button.removed and chat.said == []

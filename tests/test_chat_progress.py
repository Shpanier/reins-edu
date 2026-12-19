"""The "working on it" block of the student chat (student_app/app.py, _Progress):
while the lecturer reviews, the wait shows as steps that advance by themselves and
fold when it is over. The steps never say which answers are written or what kind,
and the answer comes in its own message, without the server's waiting line."""
import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "student_app"))

import chat_texts  # noqa: E402


class _Msg:
    sent: list = []

    def __init__(self, content="", **_):
        self.content = content
        self.removed = False
        self.versions = []

    async def send(self):
        _Msg.sent.append(self)
        self.versions.append(self.content)
        return self

    async def update(self):
        self.versions.append(self.content)

    async def stream_token(self, tok):
        self.content += tok

    async def remove(self):
        self.removed = True


@pytest.fixture
def app(monkeypatch):
    spec = importlib.util.spec_from_file_location("reins_student_chat_progress", ROOT / "student_app" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    store = {"session_id": "s", "token": "t", "lang": "en"}
    _Msg.sent = []

    async def task_end():
        pass

    monkeypatch.setattr(mod, "cl", SimpleNamespace(
        Message=_Msg,
        Action=lambda **k: SimpleNamespace(**k),
        context=SimpleNamespace(emitter=SimpleNamespace(task_end=task_end)),
        user_session=SimpleNamespace(get=lambda k, d=None: store.get(k, d), set=store.__setitem__)))
    monkeypatch.setattr(mod, "_lang", lambda: "en")
    # The same steps, a hundred times faster.
    monkeypatch.setattr(mod, "_WORK_STEPS", {k: tuple((key, None if t is None else t / 100) for key, t in v)
                                             for k, v in mod._WORK_STEPS.items()})
    mod.store = store
    return mod


def test_steps_are_general_words():
    """Nothing in the steps tells which kind of answer is written (a hint, a direct one, a full one)."""
    for key, (he, en) in chat_texts.TEXTS.items():
        if key.startswith("work_"):
            assert not any(w in en.lower() for w in ("hint", "direct", "full", "short", "long", "model", "ai"))
            assert not any(w in he for w in ("רמז", "ישירה", "מלאה", "קצרה", "ארוכה", "מודל"))


def test_question_steps_advance_then_fold(app):
    async def run():
        prog = await app._Progress("question").start()
        first = prog.msg.content
        await asyncio.sleep(0.4)
        running = prog.msg.content
        await prog.done()
        return first, running, prog.msg.content
    first, running, over = asyncio.run(run())
    assert first.startswith("⚙️") and first.count("\n- ") == 1 and "◌ Question sent" in first
    # Every step shown, all but the last one ticked.
    assert running.count("\n- ") == 5 and running.count("✓") == 4
    assert running.rstrip().endswith("◌ Your lecturer is choosing and refining the answer")
    assert over.startswith("☑️ Done · ") and "◌" not in over


def test_held_quiz_answer_waits_on_the_last_step(app):
    async def run():
        prog = await app._Progress("answer").start()
        await asyncio.sleep(0.2)
        before = prog.msg.content
        await prog.reach_end()
        app.store["wait_quiz"] = prog
        after = prog.msg.content
        await app._end_wait("wait_quiz")
        return before, after, prog.msg.content
    before, after, over = asyncio.run(run())
    # The lecturer's step comes only once the answer really waits for them.
    assert "deciding" not in before and before.count("\n- ") == 3
    assert after.rstrip().endswith("◌ Your lecturer is deciding how to go on")
    assert over.startswith("☑️") and app.store["wait_quiz"] is None


class _Stream:
    def __init__(self, chunks, headers):
        self.chunks, self.headers, self.status_code = chunks, headers, 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def aiter_text(self):
        for c in self.chunks:
            await asyncio.sleep(0.05)
            yield c


def test_review_answer_comes_under_the_steps(app, monkeypatch):
    chunks = ["🧑‍🏫 _Your teacher is reviewing your question — one moment…_\n\n", "The port ", "is 8080."]

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def stream(self, *a, **k):
            return _Stream(chunks, {"X-Reins-Review": "1"})

    monkeypatch.setattr(app.httpx, "AsyncClient", Client)
    monkeypatch.setattr(app, "_was_reset", lambda r: False)

    async def record(*e):
        pass
    monkeypatch.setattr(app, "_record", record)
    asyncio.run(app._ask("Which port?"))
    first, prog, answer = _Msg.sent
    assert first.removed  # the empty message the chat began with
    assert prog.content.startswith("☑️")
    assert "reviewing" not in answer.content and answer.content.endswith("The port is 8080.")
    assert answer.content.startswith("💬")

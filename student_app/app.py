import asyncio
import datetime
import logging
import os
import re
import secrets
import sys
import time
import uuid
import warnings
from http.cookies import CookieError, SimpleCookie

import chainlit as cl
import httpx
from chainlit.session import WebsocketSession
from dotenv import load_dotenv

try:  # mounted by the REINS Edu server, whose folder is on sys.path
    from backend import datadir
    load_dotenv(datadir.env_file())
except ImportError:  # run on its own: the old way, a .env in the current folder
    load_dotenv()

# The chat's own lines, in Hebrew and English (this folder isn't a package:
# Chainlit loads this file by its path).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bidi import isolate as _isolate  # noqa: E402
from chat_texts import text as _text  # noqa: E402

BACKEND = os.environ.get("BACKEND_URL", "http://127.0.0.1:8010")

# Quiet the chatty libraries chainlit pulls in. Errors/warnings still print.
for noisy in ("httpx", "httpcore", "socketio", "engineio", "asyncio", "watchfiles", "uvicorn.access"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

log = logging.getLogger("reins.student")


# With CHAINLIT_AUTH_SECRET set (make one with `chainlit create-secret`), Chainlit
# shows its own login page, with a hidden password field. Without it, the chat
# asks for the username and then the password (typed in plain sight).
AUTH_PAGE = bool(os.environ.get("CHAINLIT_AUTH_SECRET", "").strip())

_HEBREW = re.compile(r"[֐-׿]")

# The cookie that holds the student's choice of language (public/reins-chat.js).
LANG_COOKIE = "reins_lang"


def _cookie(name: str) -> str:
    """A cookie that came with the chat's connection, or ""."""
    try:
        raw = (cl.context.session.environ or {}).get("HTTP_COOKIE", "")
    except Exception:  # no chat session yet
        return ""
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except CookieError:
        return ""
    return jar[name].value if name in jar else ""


def _picked_lang() -> str:
    """The language the student chose with the English/Hebrew switch in the
    chat's top bar (public/reins-chat.js keeps it in the LANG_COOKIE cookie,
    which comes with the chat's connection), or "" when they haven't."""
    picked = _cookie(LANG_COOKIE)
    return picked if picked in ("he", "en") else ""


# The language switch reloads the page: Chainlit's own labels only change on a
# load. Signed in by the chat itself (no sign-in page), the sign-in lives in
# this page's chat session alone, so before the reload the page asks for a
# pass (on_window_message): good once, for PASS_SECONDS, kept in this process.
# The new page brings it back in the PASS_COOKIE cookie, and the chat carries on
# in the same lab, signed in (on_chat_start). The pass names the sign-in and
# the lab; it is not the sign-in itself.
PASS_COOKIE = "reins_resume"
PASS_SECONDS = 300  # a slow connection or a busy server may take a while to open the next page
_passes: dict[str, dict] = {}


def _issue_pass(keep: dict) -> str:
    """A one-time pass for `keep` ({"login", "course_id", "exercise_id"})."""
    now = time.monotonic()
    for old in [k for k, v in _passes.items() if v["until"] < now]:
        _passes.pop(old, None)
    ticket = secrets.token_urlsafe(24)
    _passes[ticket] = {"keep": keep, "until": now + PASS_SECONDS}
    return ticket


def _take_pass():
    """What the pass in the PASS_COOKIE cookie stands for, or None. A pass
    works once."""
    ticket = _cookie(PASS_COOKIE)
    held = _passes.pop(ticket, None) if ticket else None
    if not held or held["until"] < time.monotonic():
        return None
    return held["keep"]


def _lang() -> str:
    """The language of the chat's own lines for this student: "he" or "en"
    (student_app/chat_texts.py). The lecturer's setting CHAT_LANGUAGE=he|en
    fixes it. On "auto" it is the student's own choice (_picked_lang), then
    the lab's language once a lab is open (_follow_lab), and before that
    (signing in, choosing a course) the browser's language: its first one,
    which Chainlit's own labels follow too."""
    forced = os.environ.get("CHAT_LANGUAGE", "auto").strip().lower()
    if forced in ("he", "en"):
        return forced
    picked = _picked_lang()
    if picked:
        return picked
    try:
        chosen = cl.user_session.get("lang")
        browser = cl.context.session.language or ""
    except Exception:  # no chat session yet
        return "en"
    if chosen:
        return chosen
    return "he" if browser.lower().startswith("he") else "en"


def _follow_lab(exercise: dict) -> None:
    """From here on the chat speaks the lab's language: Hebrew when the lab's
    brief is written in Hebrew (the rule the server's own notes follow,
    backend/pacing.py), otherwise English."""
    steps = exercise.get("steps") or []
    sample = f"{steps[0].get('title', '') if steps else ''} {exercise.get('brief_md') or ''}"
    cl.user_session.set("lang", "he" if _HEBREW.search(sample) else "en")


def _t(key: str, **values) -> str:
    return _text(key, _lang(), **values)


def _title(item: dict, lang: str = None) -> str:
    """An exercise's title in the chat's language (or in `lang`)."""
    return (item.get("title_he") or item["title_en"]) if (lang or _lang()) == "he" else item["title_en"]


# --- the exercise menu at the top of the page ------------------------------------------
# With the sign-in page, the header holds a menu of the exercises the student may
# open: one Chainlit chat profile per (course, exercise). It is read from the
# server on every page load (GET /api/my-exercises), so an exercise the teacher
# offered after the student signed in is there too. Choosing an entry starts the
# chat again in that exercise. Each exercise keeps its own session on the server,
# so going back to one continues from where the student was. The server also
# says which entry opens by itself (backend/courses.py, choices()): the exercise
# the student was just in, else today's meeting's, else the course's default.

# Chainlit looks for per-profile settings by running the menu's callback outside
# the event loop, which can't work inside the server; it ignores the failure, and
# only a warning about the never-awaited coroutine is left. The menu sets none.
warnings.filterwarnings("ignore", message=r"coroutine .*wrapper.* was never awaited", category=RuntimeWarning)


async def _my_exercises(token: str):
    """GET /api/my-exercises: {courses, suggested}; None when it can't be read
    (no server, or a sign-in the server no longer knows)."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{BACKEND}/api/my-exercises", headers={"Authorization": f"Bearer {token}"})
        if r.status_code == 200:
            return r.json()
        log.warning("my-exercises: HTTP %s", r.status_code)
    except httpx.HTTPError as e:
        log.warning("my-exercises failed: %s", e)
    return None


def _when(value: str) -> str:
    """A server time (UTC) as the class's local date and time, 12.11.2026 14:05."""
    try:
        t = datetime.datetime.fromisoformat(value.replace("Z", "")).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return value
    return t.astimezone().strftime("%d.%m.%Y %H:%M")


def _menu(data: dict, lang: str) -> list:
    """The menu's entries: one per exercise of each course, in the course's order.
    An entry's name is "course_id/exercise_id" (what on_chat_start gets back);
    the student sees the exercise's title (with the course when two titles are
    the same), ⭐ on the lecturer's pick, and, beside it, the course and when
    they last worked on it."""
    suggested = data.get("suggested") or {}
    entries = [(c, e) for c in data.get("courses") or [] for e in c["exercises"]]
    titles = [_title(e, lang) for _, e in entries]
    menu = []
    for (course, ex), title in zip(entries, titles):
        if titles.count(title) > 1:
            title = f"{title} · {course['name']}"
        pick = ex["exercise_id"] == course.get("default_exercise")
        lines = [_text("menu_course", lang, course=course["name"])]
        if pick:
            lines.append(_text("menu_pick", lang))
        lines.append(_text("menu_last", lang, when=_when(ex["last_active_at"])) if ex.get("last_active_at")
                     else _text("menu_new", lang))
        menu.append(cl.ChatProfile(
            name=f"{course['course_id']}/{ex['exercise_id']}",
            display_name=f"{title} ⭐" if pick else title,
            markdown_description="\n\n".join(lines),
            default=(suggested.get("course_id"), suggested.get("exercise_id"))
            == (course["course_id"], ex["exercise_id"]),
        ))
    return menu


# A short message that means "I finished this step" in a class-paced lab: the
# typed form of the step's button.
_DONE_TEXT = re.compile(r"^\s*(סיימתי|סיימנו|גמרתי|גמרנו|הבא|השלב הבא|done|next)\s*[.!]*\s*$", re.I)


async def _login(code: str, password: str):
    """POST /api/login. The dev launcher starts the backend, this app, and the
    browser at once, so on a fresh boot our first request can beat uvicorn to
    the port: retry a few times with backoff. None when the server is unreachable."""
    for attempt in range(5):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                return await client.post(f"{BACKEND}/api/login", json={"code": code, "password": password})
        except httpx.HTTPError as e:
            log.warning("login request failed (attempt %d/5): %s", attempt + 1, e)
            await asyncio.sleep(1.5)
    return None


if AUTH_PAGE:
    @cl.password_auth_callback
    async def auth_callback(username: str, password: str):
        r = await _login(username.strip().upper(), password)
        if r is None or r.status_code != 200:
            return None
        return cl.User(identifier=username.strip().lower(), metadata={"login": r.json()})

    @cl.set_chat_profiles
    async def exercise_menu(current_user: cl.User = None, language: str = None):
        """The exercise menu for this student, read from the server now. None (no
        menu) when they are in no course, or the server can't say."""
        login = ((current_user.metadata or {}).get("login") or {}) if current_user else {}
        data = await _my_exercises(login["token"]) if login.get("token") else None
        if not data:
            return None
        # `language` is the browser's, or the student's choice of language
        # (public/reins-chat.js hands Chainlit that one).
        forced = os.environ.get("CHAT_LANGUAGE", "auto").strip().lower()
        lang = forced if forced in ("he", "en") else ("he" if (language or "").lower().startswith("he") else "en")
        return _menu(data, lang) or None


async def _prompt(text: str, timeout: int = 600, kind: str = "", step: int = None) -> str:
    """Ask the student and wait for the answer. With `kind` (e.g. "output",
    "answer"), the question and the answer go into the transcript; login
    prompts pass none, so a password is never recorded."""
    res = await cl.AskUserMessage(content=text, timeout=timeout).send()
    # After the answer Chainlit marks a task as running again, for the message
    # handler that asked to end. An action (an HTTP call) or the poller never
    # does, and the chat would stay busy with every button disabled.
    await cl.context.emitter.task_end()
    answer = (res or {}).get("output", "").strip()
    if kind:
        await _record({"author": "tutor", "kind": "quiz" if kind == "answer" else "text",
                       "step": step, "content": text},
                      *([{"author": "student", "kind": kind, "step": step, "content": answer}] if answer else []))
    return answer


# --- the transcript (backend/transcript.py) ----------------------------------------
# Everything this chat shows after login, and everything the student writes,
# is appended to the session's transcript on the server, tagged with this
# chat's id. A new login replays it and carries on from the same place. While
# the chat is open it shows what it didn't write itself: the server's notes
# (the teacher sent the student back, deleted a question, answered one the
# student no longer waited for) and what another open chat of the same session
# wrote (a second tab, or the chat before a reload).

async def _record(*entries: dict) -> None:
    """Append entries to the transcript; a failure only costs the replay."""
    sid = cl.user_session.get("session_id")
    if not sid or not cl.user_session.get("history") or not entries:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{BACKEND}/api/transcript/{sid}", headers=_auth(),
                                  json={"entries": list(entries), "client": _client_id()})
        if _was_reset(r):
            return
        if r.status_code != 200:
            log.warning("transcript: HTTP %s %s", r.status_code, r.text[:200])
    except httpx.HTTPError as e:
        log.warning("transcript failed: %s", e)


# --- the lecturer's switches (backend/switches.py) ------------------------------------
# Read when the chat opens and again every SWITCHES_EVERY looks of the poller, so a
# switch the lecturer turns on or off reaches an open chat without a reload.
SWITCHES_EVERY = 10

def _on(name: str) -> bool:
    return bool((cl.user_session.get("switches") or {}).get(name))


async def _load_switches() -> None:
    """GET /api/chat-switches; on a change, the buttons under the message box and the
    sheet beside the chat follow. What can't be read stays as it was."""
    before = cl.user_session.get("switches")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{BACKEND}/api/chat-switches/{cl.user_session.get('session_id')}", headers=_auth())
        if r.status_code != 200:
            return
        now = r.json()
    except (httpx.HTTPError, ValueError) as e:
        log.warning("switches: %s", e)
        return
    if now == before:
        return
    cl.user_session.set("switches", now)
    await _offer_my_work()
    if bool(now.get("sheet_panel")) != bool((before or {}).get("sheet_panel")):
        await _send_sheet()


def _shown(content: str) -> str:
    """A message as the student sees it: English inside Hebrew lines kept in its
    place (mixed_text). What is recorded, and what the tutor gets, stays as written."""
    return _isolate(content) if _on("mixed_text") else content


async def _send_sheet() -> None:
    """Hand the page the opening message as HTML, for the panel beside the chat
    (public/reins-chat.js); nothing when the switch is off, and the panel goes."""
    sheet = {}
    if _on("sheet_panel"):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.get(f"{BACKEND}/api/sheet/{cl.user_session.get('session_id')}", headers=_auth())
            sheet = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError) as e:
            log.warning("sheet: %s", e)
    await cl.send_window_message({"reins": "sheet", "html": sheet.get("html") or "", "title": sheet.get("title") or "",
                                  "lang": sheet.get("lang") or ""})


async def _say(content: str, kind: str = "text", step: int = None, actions=None, record: bool = True):
    """Show a message (and record it). Every message after login goes through here."""
    msg = cl.Message(content=_shown(content), actions=actions or [])
    await msg.send()
    if record:
        await _record({"author": "tutor", "kind": kind, "step": step, "content": content})
    return msg


def _client_id() -> str:
    """This open chat's id (one per browser tab and login)."""
    cid = cl.user_session.get("client_id")
    if not cid:
        cid = uuid.uuid4().hex
        cl.user_session.set("client_id", cid)
    return cid


async def _transcript(after: int = 0, others_only: bool = False, from_restart: bool = False,
                      before: int = None):
    """GET the transcript (entries after id `after`; others_only: not what this
    chat wrote; from_restart: only since the latest fresh start; before: only
    the entries before that id). None when it can't be read."""
    params = {"after": after, **({"exclude_client": _client_id()} if others_only else {})}
    if from_restart:
        params["from_restart"] = "true"
    if before is not None:
        params["before"] = before
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{BACKEND}/api/transcript/{cl.user_session.get('session_id')}",
                                 headers=_auth(), params=params)
        if r.status_code == 200:
            return r.json()
        if not _was_reset(r):
            log.warning("transcript read: HTTP %s", r.status_code)
    except httpx.HTTPError as e:
        log.warning("transcript read failed: %s", e)
    return None


# --- the lecturer reset the exercise for this student (backend/resets.py) ------------
# The session is gone: the server answers every request about it with 410. The
# poller (or the next message) notices, the chat says so, and the page reloads
# into a new session: the exercise from scratch, as for a new student, with
# nothing of the earlier chat. The same sign-in and lab come back through a
# pass, as for the language switch (public/reins-chat.js, "start-over", keeps
# it in a cookie). The reload is Chainlit's own ("reload"): it drops this chat
# session at once, and with it this chat's poller, rather than at the end of
# Chainlit's session_timeout.
RESET_RELOAD_SECONDS = 4  # time to read the note before the page reloads

def _was_reset(r) -> bool:
    """Is `r` the server's answer that the lecturer reset this exercise for
    the student? Then the chat starts over (_start_over) at the next look."""
    if r is not None and r.status_code == 410:
        cl.user_session.set("reset_by_lecturer", True)
        return True
    return False


async def _start_over(again: bool = False) -> None:
    """Say that the lecturer reset the exercise and have the page reload into
    a new session (once; `again`: say it again). Nothing more is recorded:
    the old session is gone."""
    if cl.user_session.get("started_over") and not again:
        return
    cl.user_session.set("started_over", True)
    cl.user_session.set("awaiting_output", None)
    _interrupt_pick()
    keep = None if AUTH_PAGE else cl.user_session.get("keep")
    ticket = _issue_pass(keep) if keep else ""
    await cl.Message(content=_t("reset_by_lecturer")).send()
    await cl.send_window_message({"reins": "start-over", "pass": ticket})
    await asyncio.sleep(RESET_RELOAD_SECONDS)
    await cl.context.emitter.emit("reload", {})


def _earlier_button(restart_id: int) -> cl.Action:
    """Opens the conversation from before a fresh start."""
    return cl.Action(name="earlier_chat", payload={"before": restart_id}, label=_t("earlier_button"))


async def _replay() -> list[dict]:
    """Show the session's earlier conversation. Returns its entries ([] = a new
    session, or a fresh start with nothing after it yet). After a fresh start
    (the lecturer sent the student back to the first step) only what came after
    it, under the lecturer's note and a button that opens the earlier chat."""
    t = await _transcript(from_restart=True)
    if not t or not t.get("enabled"):
        cl.user_session.set("history", bool(t and t.get("enabled")))
        return []
    cl.user_session.set("history", True)
    cl.user_session.set("seen", t.get("last_id") or 0)
    entries = t.get("entries") or []
    restart = t.get("restart")
    if restart:
        actions = [_earlier_button(restart["id"])] if t.get("earlier") else []
        await cl.Message(content=restart["content"], actions=actions).send()
    if not entries:
        return []
    if t.get("truncated"):
        await cl.Message(content=_t("older_hidden")).send()
    for e in entries:
        if e["author"] == "student":
            await cl.Message(content=e["content"], author="student", type="user_message").send()
        else:
            await cl.Message(content=_shown(e["content"])).send()
    await cl.Message(content=_t("resumed", title=cl.user_session.get("title") or "")).send()
    return entries


async def _sync_others() -> None:
    """Show what this chat didn't write: the server's notes and another open
    chat's messages. Call with the lock."""
    if not cl.user_session.get("history"):
        return
    t = await _transcript(after=cl.user_session.get("seen") or 0, others_only=True)
    for e in (t or {}).get("entries") or []:
        cl.user_session.set("seen", e["id"])
        if e["author"] != "student" and e["kind"] in ("reset", "restart"):
            # The teacher moved the student (back, forward, or the same step over):
            # stop whatever the chat was waiting for. The note says so.
            cl.user_session.set("awaiting_output", None)
            _interrupt_pick()
            await _end_wait("wait_output")
            await _end_wait("wait_quiz")
        elif e["author"] != "student" and e["kind"] == "cancelled":
            # A question was withdrawn: "your answer, or a question?" about it is void.
            _interrupt_pick("probe")
        if e["author"] == "student":
            await cl.Message(content=e["content"], author="student", type="user_message").send()
        elif e["kind"] == "returned" and e.get("step"):
            # The teacher sent the step's output back: paste again from here.
            cl.user_session.set("in_review", None)
            await _end_wait("wait_output")
            await cl.Message(content=_shown(e["content"]), actions=[_paste_again(e["step"])]).send()
        elif e["kind"] == "restart":
            # Back to the first step: the lab starts over, as for a new student.
            await cl.Message(content=e["content"] + "\n\n" + _t("restart_reload"),
                             actions=[_earlier_button(e["id"])]).send()
        else:
            await cl.Message(content=_shown(e["content"])).send()
        if e["kind"] in ("reset", "restart"):
            _forget_shown()
            cl.user_session.set("reset_shown", True)
        if e["kind"] == "restart" and cl.user_session.get("exercise"):
            # (Recorded as this chat's own entry: the next poll leaves it out.)
            await _send_briefing(cl.user_session.get("exercise"), cl.user_session.get("variant"),
                                 cl.user_session.get("mode"), bool(cl.user_session.get("paced")))


async def _open_questions() -> None:
    """After a new login: the questions still with the teacher."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{BACKEND}/api/reviews/open/{cl.user_session.get('session_id')}",
                                 headers=_auth())
        open_q = r.json() if r.status_code == 200 else []
    except httpx.HTTPError as e:
        log.warning("open questions failed: %s", e)
        return
    if open_q:
        lines = "\n".join(f"- «{' '.join(q['question'].split())[:120]}»" for q in open_q)
        await _say(_t("still_with_lecturer", lines=lines), record=False)


def _since_reset(entries: list[dict]) -> list[dict]:
    """The entries after the last time the teacher moved the student."""
    since = entries
    for i, e in enumerate(entries):
        if e["kind"] in ("reset", "restart"):
            since = entries[i + 1:]
    return since


async def _shown_probe(entries: list[dict]) -> None:
    """After a new login: the open question the replayed conversation already
    shows is not asked again. (It was, at every login, and piled up in the
    transcript, one more copy each time.)"""
    probes = await _pending_probes()
    if probes and any(e["kind"] == "quiz" and probes[0]["body"] in e["content"] for e in _since_reset(entries)):
        cl.user_session.set("probe_shown", probes[0]["id"])


def _forget_shown() -> None:
    """After a reset: show the step the student is on again, as if new."""
    for key in ("shown_step", "waiting_for", "in_review", "awaiting_output"):
        cl.user_session.set(key, None)
    cl.user_session.set("finished_note", False)
    cl.user_session.set("quiz_held", False)


def _resume_marks(entries: list[dict], st: dict) -> None:
    """What the replayed conversation already shows, since the last reset: the
    current step's text, the note that the student waits for the teacher, the
    end of the lab. So a new login doesn't repeat them."""
    since = _since_reset(entries)
    cur = st["current"]
    if st.get("open") and any(e["kind"] == "step" and e["step"] == cur for e in since):
        cl.user_session.set("shown_step", cur)
        cl.user_session.set("resume_button", True)
    if st.get("waiting_teacher") and any(e["kind"] == "note" and e["step"] == cur for e in since):
        cl.user_session.set("waiting_for", cur)
    if st.get("finished") and any(e["kind"] == "note" and e["step"] == st["total"] + 1 for e in since):
        cl.user_session.set("finished_note", True)
    if st.get("waiting_review"):
        cl.user_session.set("in_review", cur)
    if st.get("quiz_review"):
        cl.user_session.set("quiz_held", True)


async def _chat_login():
    """Login inside the chat (no Chainlit login page). The login response, or None."""
    dev_code = os.environ.get("DEV_AUTO_LOGIN_CODE", "").strip().upper()
    # Served by the class server (STUDENT_CHAT_PATH): every student would be
    # logged in as the dev account, so the dev shortcut is off there.
    if dev_code and os.environ.get("STUDENT_CHAT_PATH", "").strip():
        log.warning("DEV_AUTO_LOGIN_CODE ignored: the chat is served to students at STUDENT_CHAT_PATH")
        dev_code = ""
    if dev_code:
        await cl.Message(content=f"🛠️ Dev mode: auto-login with `{dev_code}`.").send()
        code, password = dev_code, dev_code  # the default password is the code
    else:
        by_email = await _email_signin_on()
        code = (await _prompt(_t("ask_username_email" if by_email else "ask_username"))).strip()
        if not code:
            await cl.Message(content=_t("no_username")).send()
            return None
        if by_email and "@" in code:
            return await _chat_email_login(code)
        code = code.upper()
        password = await _prompt(_t("ask_password"))
        if not password:
            await cl.Message(content=_t("no_password")).send()
            return None
    r = await _login(code, password)
    if r is None:
        await cl.Message(content=_t("no_server")).send()
        return None
    if r.status_code in (401, 429):
        await cl.Message(content=_t("wrong_login" if r.status_code == 401 else "too_many_logins")).send()
        return None
    if r.status_code != 200:
        await cl.Message(content=_t("login_failed")).send()
        return None
    return r.json()


async def _api_post(path: str, body: dict):
    """POST to this server's API; None when it can't be reached."""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            return await client.post(f"{BACKEND}{path}", json=body)
    except httpx.HTTPError as e:
        log.warning("%s failed: %s", path, e)
        return None


async def _email_signin_on() -> bool:
    """Does the lecturer let students sign in with a code sent by email?"""
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{BACKEND}/api/login/methods")
        return r.status_code == 200 and bool(r.json().get("email"))
    except (httpx.HTTPError, ValueError):
        return False


async def _chat_email_login(addr: str):
    """Sign in with a code sent to this address (the chat without its sign-in
    page). The login response, or None."""
    r = await _api_post("/api/login/email", {"email": addr, "to": "chat", "lang": _lang()})
    if r is None:
        await cl.Message(content=_t("no_server")).send()
        return None
    if r.status_code != 200:
        key = {422: "bad_email", 429: "too_many_codes"}.get(r.status_code, "login_failed")
        await cl.Message(content=_t(key)).send()
        return None
    for attempt in range(3):
        code = await _prompt(_t("ask_email_code", email=addr) if attempt == 0 else _t("wrong_email_code"))
        if not code:
            break
        v = await _api_post("/api/login/email/verify", {"email": addr, "code": code, "to": "chat"})
        if v is None:
            await cl.Message(content=_t("no_server")).send()
            return None
        if v.status_code == 200:
            return v.json()
        if v.status_code != 401:
            break
    await cl.Message(content=_t("email_code_failed")).send()
    return None


# What _pick returns when the teacher's change# What _pick returns when the teacher's change (a reset, a withdrawn question)
# or a reconnect made the question void (_interrupt_pick).
_INTERRUPTED = "__interrupted__"
# The last button where the chat asks what a message was: it was sent by mistake.
_CANCEL = "cancel"


async def _pick(question: str, options: list[tuple[str, str]], about: str = ""):
    """One button per (value, label); the chosen value, None on timeout, or
    _INTERRUPTED when it was cancelled meanwhile. `about`: what it is about
    ("step", "probe"), so a change can cancel only the questions it makes void."""
    ask = cl.AskActionMessage(
        content=question,
        actions=[cl.Action(name="pick", payload={"value": v}, label=label) for v, label in options],
        timeout=600,
    )
    task = asyncio.ensure_future(ask.send())
    cl.user_session.set("open_pick", {"task": task, "about": about})
    try:
        res = await task
    except asyncio.CancelledError:
        if cl.user_session.get("interrupted_pick") is not task:
            raise  # the chat itself is being stopped
        for action in ask.actions:
            try:
                await action.remove()
            except Exception:  # the browser may be gone; nothing to tidy then
                pass
        ask.content = f"{question}\n\n{_t('stopped')}"
        await ask.update()
        await cl.context.emitter.clear("clear_ask")
        await cl.context.emitter.task_end()
        return _INTERRUPTED
    finally:
        if (cl.user_session.get("open_pick") or {}).get("task") is task:
            cl.user_session.set("open_pick", None)
    # Chainlit then replaces the question with "Selected: …" in English; keep
    # the question, with the answer under it, in the chat's language.
    ask.content = f"{question}\n\n**{res['label']}**" if res else f"{question}\n\n{_t('nothing_chosen')}"
    await ask.update()
    return ((res or {}).get("payload") or {}).get("value")


def _interrupt_pick(about: str = None) -> bool:
    """Cancel the open button question (only one about `about`, when given)."""
    op = cl.user_session.get("open_pick")
    if not op or op["task"].done() or (about is not None and op["about"] != about):
        return False
    cl.user_session.set("interrupted_pick", op["task"])
    op["task"].cancel()
    return True


async def _choose(courses: list[dict]):
    """(course_id, exercise_id) the student opens. (None, None) when they are in
    no course; False when they didn't choose in time. One course with one
    exercise needs no question; the course's default is listed first."""
    if not courses:
        return None, None
    course = courses[0]
    if len(courses) > 1:
        chosen = await _pick(_t("choose_course"), [(c["course_id"], c["name"]) for c in courses])
        if chosen in (None, _INTERRUPTED):
            return False
        course = next(c for c in courses if c["course_id"] == chosen)
    exercises = course["exercises"]
    if len(exercises) == 1:
        return course["course_id"], exercises[0]["exercise_id"]
    exercises = sorted(exercises, key=lambda e: e["exercise_id"] != course["default_exercise"])
    options = [(e["exercise_id"], _title(e)
                + (" ⭐" if e["exercise_id"] == course["default_exercise"] else "")) for e in exercises]
    chosen = await _pick(_t("choose_exercise", course=course["name"]), options)
    if chosen in (None, _INTERRUPTED):
        return False
    return course["course_id"], chosen


@cl.on_chat_start
async def on_chat_start():
    """Log in (login page or chat), choose a course and exercise when there is a
    choice, then show the briefing (and, in a class-paced lab, the open step)."""
    user = cl.user_session.get("user")
    # Back from the language switch's reload: the same sign-in and lab.
    back = None if AUTH_PAGE else _take_pass()
    if AUTH_PAGE and user:
        login = (user.metadata or {}).get("login")
    else:
        login = back["login"] if back else await _chat_login()
    if not login:
        return
    token = login["token"]
    auth = {"Authorization": f"Bearer {token}"}

    # The exercise: the one chosen in the menu at the top of the page; without a
    # menu (the chat signs in by itself, or the student is in no course) the chat
    # asks, from the list the server gives now (the sign-in page's list is as old
    # as the sign-in, which lasts days).
    profile = cl.user_session.get("chat_profile") if AUTH_PAGE else None
    fresh = await _my_exercises(token) if AUTH_PAGE else None
    courses = fresh["courses"] if fresh else login.get("courses") or []
    if profile and "/" in profile:
        course_id, exercise_id = profile.split("/", 1)
    elif back:
        course_id, exercise_id = back["course_id"], back["exercise_id"]
    else:
        choice = await _choose(courses)
        if choice is False:
            await cl.Message(content=_t("no_choice")).send()
            return
        course_id, exercise_id = choice
    # More than one exercise in the menu: say how to switch.
    switchable = bool(profile) and sum(len(c["exercises"]) for c in courses) > 1
    body = {k: v for k, v in (("course_id", course_id), ("exercise_id", exercise_id)) if v}

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            s = await client.post(f"{BACKEND}/api/sessions", json=body, headers=auth)
            if s.status_code in (403, 404) and profile:
                # Chosen in a menu read earlier: the teacher stopped offering it since.
                await cl.Message(content=_t("exercise_gone")).send()
                return
            s.raise_for_status()
            sess = s.json()
            # Students only ever get their own session's exercise and variant.
            ex = await client.get(
                f"{BACKEND}/api/exercises/active",
                params={"variant": sess["variant"], "session_id": sess["session_id"]},
                headers=auth,
            )
            ex.raise_for_status()
            exercise = ex.json()
    except httpx.HTTPError as e:
        log.warning("session/exercise setup failed: %s", e)
        hint = _t("hint_relogin" if AUTH_PAGE else "hint_reload")
        await cl.Message(content=_t("session_failed") + hint).send()
        return

    _follow_lab(exercise)
    cl.user_session.set("title", _title(exercise))
    paced = exercise.get("pacing") == "class"
    cl.user_session.set("token", token)
    cl.user_session.set("session_id", sess["session_id"])
    # For a fresh start while the chat is open (the briefing is shown again).
    cl.user_session.set("exercise", exercise)
    cl.user_session.set("variant", sess["variant"])
    cl.user_session.set("mode", sess["mode"])
    cl.user_session.set("paced", paced)
    # An exam (backend/exam.py): an answer is only "recorded", and there is no "My work".
    cl.user_session.set("exam", bool(exercise.get("exam")))
    # What a pass for the language switch's reload stands for (on_window_message).
    cl.user_session.set("keep", {"login": login, "course_id": course_id, "exercise_id": exercise_id})
    # One thing at a time: the poller and the "done" button both ask questions.
    cl.user_session.set("lock", asyncio.Lock())
    await _offer_my_work()
    await _load_switches()

    async with cl.user_session.get("lock"):
        history = await _replay()
        if not history:
            await _send_briefing(exercise, sess["variant"], sess["mode"], paced)
        else:
            await _open_questions()
            await _shown_probe(history)
        if switchable:
            await _say(_t("switch_hint"), record=False)
        if paced:
            st = await _get_state()
            if st and history:
                _resume_marks(history, st)
            cl.user_session.set("last_current", st["current"] if st else None)
            if st and history:
                await _resume_card(history, st)
            if cl.user_session.get("resume_button") and st and st.get("open"):
                cl.user_session.set("resume_button", False)
                await _send_finish_button(st["step"])
            await _show_state()
    # Track the poll task so we can cancel it when the chat session ends —
    # otherwise a page refresh leaks a second forever-running poller that
    # double-prompts the same probe.
    task = asyncio.create_task(_poll(sess["session_id"], token))
    cl.user_session.set("probe_task", task)


@cl.on_chat_end
async def on_chat_end():
    # Chainlit calls this on every disconnect, a short one too (Wi-Fi, a laptop
    # lid), and restores the same session when the browser reconnects, without
    # on_chat_start. Cancelling the poller here left a reconnected chat deaf to
    # the teacher (steps opened, students moved, questions) in November 2026.
    # So the poller only pauses until the browser is back, and stops when
    # Chainlit drops the session (_poll).
    cl.user_session.set("dead_socket", cl.context.session.socket_id)


@cl.on_window_message
async def on_window_message(data):
    """The language switch asks for a pass before it reloads the page
    (public/reins-chat.js, keepSignin; _issue_pass). Chainlit hands over every
    message the page's window gets, its own replies too: only that request
    counts. The answer is "" when there is nothing to keep: not signed in yet,
    or signed in on the sign-in page, which a reload keeps anyway."""
    if not isinstance(data, dict) or data.get("reins") != "resume-pass":
        return
    keep = None if AUTH_PAGE else cl.user_session.get("keep")
    ticket = _issue_pass(keep) if keep else ""
    await cl.send_window_message({"reins": "resume-pass-for", "id": data.get("id"), "pass": ticket})


def _format_param_value(value) -> str:
    """Render a param value for humans: bools as yes/no, lists comma-joined."""
    if isinstance(value, bool):
        return _t("yes" if value else "no")
    if isinstance(value, (list, tuple)):
        return ", ".join(str(x) for x in value)
    return str(value)


def _prettify_key(key: str) -> str:
    return key.replace("_", " ").replace("-", " ").strip().capitalize()


def _format_params(params: dict, labels: list[dict]) -> str:
    """A labeled markdown list connecting each variant param to its meaning.
    `labels` (exercise-level param_labels) sets the order + friendly labels;
    any params not covered fall back to a prettified key."""
    lines: list[str] = []
    covered: set[str] = set()
    for pl in labels or []:
        key = pl.get("key")
        if key is None or key not in params:
            continue
        covered.add(key)
        label = pl.get("label") or _prettify_key(key)
        note = pl.get("note")
        suffix = f" — _{note}_" if note else ""
        lines.append(f"- **{label}:** {_format_param_value(params[key])}{suffix}")
    for key, value in params.items():
        if key in covered:
            continue
        lines.append(f"- **{_prettify_key(key)}:** {_format_param_value(value)}")
    return "\n".join(lines)


async def _send_briefing(exercise: dict, variant_id: str, mode: str, paced: bool):
    """The exercise's brief; the variant, its tests and the mode only for an
    exercise that has them (not for a class-paced lab)."""
    v = exercise.get("variant") or {}
    parts = [f"### {_title(exercise)}", exercise["brief_md"]]
    params_block = _format_params(v.get("params") or {}, exercise.get("param_labels", []))
    if params_block:
        parts.append(f"{_t('variant_head', variant=variant_id)}\n{params_block}")
    tests = v.get("test_inputs") or []
    if tests:
        parts.append(_t("tests_head") + "\n" + "\n".join(
            _t("test_line", input=t["input"], output=t["expected_output"]) for t in tests))
    if not paced:
        parts.append(_t(f"mode_{mode}") if mode in ("mentor", "coding_partner") else _t("mode_other", mode=mode))
    actions = [
        # chainlit 2.x: Action carries a `payload` dict instead of `value`.
        cl.Action(name="suggest", payload={"value": s}, label=s)
        for s in exercise.get("welcome_suggestions", [])
    ]
    await _say("\n\n".join(parts), kind="brief", actions=actions)


@cl.action_callback("earlier_chat")
async def on_earlier_chat(action: cl.Action):
    """The conversation from before a fresh start, shown on demand (not recorded)."""
    t = await _transcript(before=int(action.payload.get("before") or 0))
    entries = (t or {}).get("entries") or []
    if not entries:
        await cl.Message(content=_t("earlier_none")).send()
        return
    await cl.Message(content=_t("earlier_head")).send()
    if t.get("truncated"):
        await cl.Message(content=_t("older_hidden")).send()
    for e in entries:
        if e["author"] == "student":
            await cl.Message(content=e["content"], author="student", type="user_message").send()
        else:
            await cl.Message(content=e["content"]).send()
    await cl.Message(content=_t("earlier_end")).send()


@cl.action_callback("suggest")
async def on_suggest(action: cl.Action):
    await _record({"author": "student", "kind": "text", "content": action.payload["value"]})
    await _ask(action.payload["value"])


# --- my work: the student's own copy of the lab (backend/my_work.py) --------------------
# One HTML page with the lab, how far they got and the whole conversation. Offered
# with the note that the lab is done, and at any time by the "My work" button under
# the message box (a Chainlit command; public/reins-chat.js sends it on one click).
# Never in an exam (backend/exam.py): the server refuses it too.

_MY_WORK = {_text("cmd_my_work", "he"), _text("cmd_my_work", "en")}


def _my_work_button() -> cl.Action:
    return cl.Action(name="my_work", payload={}, label=_t("btn_my_work"))


@cl.action_callback("my_work")
async def on_my_work(action: cl.Action):
    await _send_my_work()


async def _offer_my_work() -> None:
    """The buttons under the message box, once a lab is open: "My question" and
    "Explain simply" when the lecturer turned them on (backend/switches.py), and
    "My work", which an exam never has (a lab chosen before, in the same chat,
    may have left one)."""
    def button(key: str, icon: str) -> dict:
        return {"id": _t(key), "icon": icon, "description": _t(f"{key}_tip"), "button": True, "persistent": False}

    commands = []
    if _on("question_button"):
        commands.append(button("cmd_question", "circle-help"))
    if _on("explain_simply"):
        commands.append(button("cmd_explain", "lightbulb"))
    if not cl.user_session.get("exam"):
        commands.append(button("cmd_my_work", "download"))
    try:
        await cl.context.emitter.set_commands(commands)
    except Exception as e:  # an older Chainlit: the button at the end of the lab still works
        log.warning("my-work command: %s", e)


async def _send_my_work() -> None:
    """GET /api/my-work/<session> and hand the page over as a file to save."""
    sid = cl.user_session.get("session_id")
    if not sid:
        await cl.Message(content=_t("my_work_none")).send()
        return
    if cl.user_session.get("exam"):
        await cl.Message(content=_t("my_work_exam")).send()
        return
    r = None
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(f"{BACKEND}/api/my-work/{sid}", headers=_auth(), params={"lang": _lang()})
    except httpx.HTTPError as e:
        log.warning("my work failed: %s", e)
    if _was_reset(r):
        await _start_over()
        return
    if r is not None and r.status_code == 403 and "exam" in r.text:
        # Made an exam after this chat opened.
        cl.user_session.set("exam", True)
        await _offer_my_work()
        await cl.Message(content=_t("my_work_exam")).send()
        return
    if r is None or r.status_code != 200:
        if r is not None:
            log.warning("my work: HTTP %s %s", r.status_code, r.text[:200])
        await cl.Message(content=_t("my_work_failed")).send()
        return
    found = re.search(r'filename="([^"]+)"', r.headers.get("content-disposition", ""))
    name = found.group(1) if found else "my-work.html"
    await cl.Message(content=_t("my_work_ready"), elements=[
        cl.File(name=name, content=r.content, mime="text/html", display="inline")]).send()


# --- "Explain simply" and "My question": the buttons under the message box ---------------

_EXPLAIN = {_text("cmd_explain", "he"), _text("cmd_explain", "en")}
_QUESTION = {_text("cmd_question", "he"), _text("cmd_question", "en")}


async def _explain(text: str) -> None:
    """A concept in plain words, at once (POST /api/explain). Neither the question
    nor the explanation is recorded: the lecturer sees only that it was used."""
    if not text:
        await cl.Message(content=_t("explain_what")).send()
        return
    out = cl.Message(content="")
    await out.send()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
            async with client.stream("POST", f"{BACKEND}/api/explain", headers=_auth(),
                                     json={"session_id": cl.user_session.get("session_id"),
                                           "concept": text[:600]}) as resp:
                if _was_reset(resp):
                    await out.remove()
                    await _start_over()
                    return
                if resp.status_code != 200:
                    await resp.aread()
                    out.content = (_t("explain_off") if resp.status_code == 403 and "off" in resp.text else
                                   _t("explain_too_many") if resp.status_code == 429 else
                                   _ask_error_message(resp.status_code))
                    await out.update()
                    return
                async for chunk in resp.aiter_text():
                    if chunk:
                        await out.stream_token(chunk)
    except httpx.HTTPError as e:
        log.warning("explain failed: %s", type(e).__name__)
        out.content = _t("cut")
        await out.update()
        return
    body = out.content.strip()
    if body and not body.startswith(("_⚠️", "⚠️")):
        out.content = _shown(f"{_t('explain_label')}\n\n{body}\n\n{_t('explain_private')}")
    await out.update()


async def _own_question(text: str) -> None:
    """Sent with "My question": a question, whatever the chat was waiting for. It
    still waits for that: the step's output, or the answer to our question."""
    if not text:
        await cl.Message(content=_t("question_empty")).send()
        return
    await _record({"author": "student", "kind": "text", "content": text})
    await _ask(text)
    if cl.user_session.get("probe_shown"):
        await _remind_probe()


@cl.action_callback("explain_more")
async def on_explain_more(action: cl.Action):
    """Under a short answer: the same thing at more length."""
    await action.remove()
    text = _t("explain_more_q")
    await cl.Message(content=text, author="student", type="user_message").send()
    await _record({"author": "student", "kind": "text", "content": text})
    await _ask(text)


@cl.on_message
async def on_message(msg: cl.Message):
    held = cl.user_session.get("held_answer")
    if held:
        # Another message while an answer could still be taken back: the answer goes first.
        held["go"].set()
        await held["done"].wait()
    if cl.user_session.get("reset_by_lecturer"):
        # The page didn't reload (e.g. the chat is inside another page): say it again.
        await _start_over(again=True)
        return
    if getattr(msg, "command", None) in _MY_WORK:
        # The "My work" button: the file, not a message for the tutor.
        await _send_my_work()
        if not (msg.content or "").strip():
            return
    if getattr(msg, "command", None) in _EXPLAIN:
        await _explain((msg.content or "").strip())
        return
    if getattr(msg, "command", None) in _QUESTION:
        await _own_question((msg.content or "").strip())
        return
    awaiting = cl.user_session.get("awaiting_output") if cl.user_session.get("paced") else None
    if awaiting is not None:
        # Asked for after "Done": this message is the step's output, unless it
        # reads like a question; then the student says which it is.
        text = msg.content or ""
        cl.user_session.set("awaiting_output", None)
        await _drop_paste_cancel()
        if (await _detect(text) or {}).get("reads_like_question"):
            await _record({"author": "student", "kind": "text", "content": text})
            chosen = await _question_or_output(awaiting, _label(awaiting))
            if chosen == _INTERRUPTED:
                return  # the teacher moved the student meanwhile; their note says where
            if chosen == _CANCEL:
                await _say(_t("cancelled_done", label=_label(awaiting)), step=awaiting)
                return
            if chosen != "answer":
                await _ask(text)
                return
        else:
            await _record({"author": "student", "kind": "output", "step": awaiting, "content": text})
        await _send_output(awaiting, text)
        return
    await _record({"author": "student", "kind": "text", "content": msg.content or ""})
    if cl.user_session.get("reset_by_lecturer"):
        await _start_over()
        return
    # "Done" finishes the open step, even while a question of ours is open.
    if cl.user_session.get("paced") and _DONE_TEXT.match(msg.content or ""):
        st = await _get_state()
        if st and st.get("open"):
            await _finish(st["step"]["n"])
            return
    reply = await _probe_answer(msg.content or "")
    if reply in ("answered", "cancelled"):
        return
    if reply == "question":
        # Asked while a question of ours is open: answer it, then remind them.
        await _ask(msg.content)
        await _remind_probe()
        return
    if cl.user_session.get("paced") and await _pasted_output(msg.content or ""):
        return
    await _ask(msg.content)


async def _detect(text: str):
    """What the server makes of a message while a step is open (POST
    /api/steps/detect), or None when it can't be asked."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{BACKEND}/api/steps/detect", headers=_auth(),
                                  json={"session_id": cl.user_session.get("session_id"), "text": text})
        return r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        log.warning("detect output failed: %s", e)
        return None


async def _question_or_output(n: int, label: str, needs_output: bool = True):
    """Ask the student what their message was, and record what they chose:
    "answer" (step n's output), "question", _CANCEL (sent by mistake),
    _INTERRUPTED, or None when they chose nothing in time."""
    question = _t("maybe_step_q", label=label)
    options = [("answer", _t("opt_output" if needs_output else "opt_done", label=label)),
               ("question", _t("opt_question")), (_CANCEL, _t("opt_cancel"))]
    chosen = await _pick(question, options, about="step")
    if chosen != _INTERRUPTED:
        await _record({"author": "tutor", "kind": "text", "step": n, "content": question},
                      *([{"author": "student", "kind": "text", "step": n,
                          "content": dict(options)[chosen]}] if chosen else []))
    return chosen


async def _pasted_output(text: str) -> bool:
    """A message while a step is open may be the step's answer rather than a
    question (students often type or paste instead of clicking "Done"). The
    server decides (POST /api/steps/detect, exercise.yaml output_in_chat): it is
    the step's output, a question, or "maybe", and then the student is asked
    first, before anything goes to the teacher. Finishes the step and returns
    True when it is the answer; True as well when the student cancels the message
    (it goes nowhere); False = treat it as a question."""
    d = await _detect(text)
    if not d or d["kind"] == "question":
        return False
    n, label, needs_output = d["step"], d["label"], d.get("needs_output", True)
    if d["kind"] == "maybe":
        chosen = await _question_or_output(n, label, needs_output)
        if chosen == _INTERRUPTED:
            return True  # the teacher moved the student meanwhile; their note says where
        if chosen == _CANCEL:
            await _say(_t("cancelled"), step=n)
            return True
        if chosen != "answer":
            return False
    async with cl.user_session.get("lock"):
        st = await _get_state()
        if not st or not st.get("open") or st["step"]["n"] != n:
            return False
        if d["kind"] == "output":
            await _say(_t("detected_output", label=label), kind="result", step=n)
        await _after_finish(await _post_finish(n, text if needs_output else ""), n)
    return True


# --- "working on it": the wait for the lecturer, in steps ------------------------------
# While the lecturer reviews (a question in review mode, a quiz answer held for
# review, an output that didn't match) the chat shows a small block like a model's
# reasoning: steps that advance by themselves, the last one staying until the wait
# is over; then it folds to one line with how long it took. The steps are general
# words only (chat_texts.py, work_*): never which answers are written or what kind.
# public/reins-chat.js knows the block by its first line (⚙️ / ☑️). Not recorded:
# it is only this wait's view.

# Steps of each kind of wait, each with the seconds after the start it shows at.
_WORK_STEPS = {
    "question": (("work_q_sent", 0), ("work_q_notified", 1.5), ("work_q_reading", 4),
                 ("work_q_writing", 9), ("work_q_choosing", 20)),
    "answer": (("work_a_received", 0), ("work_a_checking", 1.5), ("work_a_comparing", 4),
               ("work_a_choosing", None)),  # None: only once the answer waits for the lecturer
    "output": (("work_o_sent", 0), ("work_o_notified", 1.5), ("work_o_checking", 4)),
}


class _Progress:
    """One wait's block. start() shows it; reach_end() moves on to its last step
    (a held quiz answer); done() folds it."""

    def __init__(self, kind: str):
        self.steps = _WORK_STEPS[kind]
        self.at = 0
        self.msg = None
        self.task = None
        self.began = time.monotonic()

    def _content(self, over: bool = False) -> str:
        if over:
            head = _t("work_done", seconds=max(1, round(time.monotonic() - self.began)))
        else:
            head = _t("work_head")
        lines = [f"- {'✓' if over or i < self.at else '◌'} {_t(key)}"
                 for i, (key, _) in enumerate(self.steps[:self.at + 1])]
        return head + "\n\n" + "\n".join(lines)

    async def start(self) -> "_Progress":
        self.msg = cl.Message(content=self._content())
        await self.msg.send()
        self.task = asyncio.create_task(self._advance())
        return self

    async def _advance(self) -> None:
        try:
            while self.at + 1 < len(self.steps):
                when = self.steps[self.at + 1][1]
                if when is None:
                    return
                await asyncio.sleep(max(0.0, self.began + when - time.monotonic()))
                self.at += 1
                await self._show()
        except asyncio.CancelledError:
            pass
        except Exception as e:  # a closed chat: the block just stays as it is
            log.debug("[progress] %s", e)

    async def _show(self, over: bool = False) -> None:
        if self.msg is not None:
            self.msg.content = self._content(over)
            await self.msg.update()

    def _stop(self) -> None:
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()
        self.task = None

    async def reach_end(self) -> None:
        self._stop()
        self.at = len(self.steps) - 1
        await self._show()

    async def done(self) -> None:
        self._stop()
        try:
            await self._show(over=True)
        except Exception as e:
            log.debug("[progress] %s", e)


async def _end_wait(name: str) -> None:
    """Fold the block kept in the session under `name` (wait_output, wait_quiz), if any."""
    prog = cl.user_session.get(name)
    if prog is not None:
        cl.user_session.set(name, None)
        await prog.done()


async def _ask(text: str):
    token = cl.user_session.get("token")
    session_id = cl.user_session.get("session_id")
    if not token or not session_id:
        await cl.Message(content=_t("expired")).send()
        return

    out = cl.Message(content="")
    await out.send()
    review = answer = False
    prog = None
    # 10 min — large enough to cover teacher-review mode (server holds the
    # response until the teacher picks a variant).
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0)) as client:
            async with client.stream(
                "POST",
                f"{BACKEND}/api/ask",
                json={"session_id": session_id, "message": text},
                # This chat shows the transcript: an answer the teacher sends after
                # the wait ended still reaches the student (backend/routes/review.py).
                headers={"Authorization": f"Bearer {token}", "X-Reins-Transcript": "1"},
            ) as resp:
                if _was_reset(resp):
                    await out.remove()
                    await _start_over()
                    return
                if resp.status_code != 200:
                    # Read the error body instead of streaming it in as if it
                    # were the tutor's answer.
                    await resp.aread()
                    out.content = _ask_error_message(resp.status_code)
                    await out.update()
                    return
                review = bool(resp.headers.get("X-Reins-Review"))
                answer = bool(resp.headers.get("X-Reins-Answer"))
                if review:
                    # The answer waits for the teacher, maybe for minutes. Meanwhile the
                    # chat isn't busy: the student can answer a question, finish a step,
                    # or ask something else. The wait shows as steps (_Progress), and
                    # the answer comes in a message of its own under them.
                    await cl.context.emitter.task_end()
                    await out.remove()
                    out = None
                    prog = await _Progress("question").start()
                held = ""  # review: the server's waiting line, until it is over
                async for chunk in resp.aiter_text():
                    if not chunk:
                        continue
                    if out is None:
                        held += chunk
                        if held.startswith(_REVIEW_WAIT) and "\n\n" not in held:
                            continue
                        if held.startswith(_REVIEW_WAIT):
                            held = held.split("\n\n", 1)[1]
                        if not held:
                            continue
                        await prog.done()
                        out = cl.Message(content="")
                        await out.send()
                        chunk, held = held, ""
                    await out.stream_token(chunk)
    except httpx.HTTPError as e:
        log.warning("ask stream failed: %s", e)
        if prog is not None:
            await prog.done()
        if out is None:
            out = cl.Message(content="")
            await out.send()
        out.content = _t("cut")
        await out.update()
        return
    if out is None:
        # The wait ended with nothing more (the server always says something; just in case).
        await prog.done()
        out = cl.Message(content=_t("cut"))
        await out.send()
    if review or answer:
        out.content = _answer_card(out.content, review)
    reply = out.content
    out.content = _shown(reply)
    await out.update()
    await _record({"author": "tutor", "kind": "text", "content": reply})
    if _on("short_answers") and reply.startswith("💬") and text != _t("explain_more_q"):
        await cl.Action(name="explain_more", payload={}, label=_t("btn_explain_more")).send(for_id=out.id)


# What the server sends first while the lecturer reviews a question
# (backend/routes/ask.py, _gen_review), and the replies that are not an answer yet:
# not answered in time, the question deleted, no lecturer.
_REVIEW_WAIT = "🧑‍🏫 _"
_NOT_AN_ANSWER = ("⏳", "🗑️", "_⚠️", "⚠️")


def _answer_card(text: str, review: bool) -> str:
    """An answer to the student's own question, with its first line: chat_texts'
    answer_label ("💬 Answer"), or answer_label_review when the lecturer reviewed
    it ("💬 Answer from your teacher"). public/reins-chat.js
    shows a message that starts so as an answer card. In review mode the line
    that the lecturer is looking at the question goes once the answer is here;
    a reply that isn't an answer stays as it came."""
    body = text.strip()
    if review and body.startswith(_REVIEW_WAIT):
        body = body.split("\n\n", 1)[1].strip() if "\n\n" in body else ""
    if not body or body.startswith(_NOT_AN_ANSWER):
        return text
    return f"{_t('answer_label_review' if review else 'answer_label')}\n\n{body}"


def _ask_error_message(status: int) -> str:
    if status in (401, 403):
        return _t("expired_login")
    return _t("unavailable")


# --- class-paced labs (backend/pacing.py) --------------------------------------------
# The server says which step is open to this student; the chat shows each step
# once, with a "done" button. The teacher opens later steps from the dashboard,
# and the poller shows them here when they open.

def _auth() -> dict:
    return {"Authorization": f"Bearer {cl.user_session.get('token')}"}


async def _get_state():
    """GET /api/steps/state: where the student is. None when it can't be read."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{BACKEND}/api/steps/state/{cl.user_session.get('session_id')}",
                                 headers=_auth())
        if r.status_code == 200:
            st = r.json()
            if st.get("step"):
                labels = cl.user_session.get("labels") or {}
                labels[st["step"]["n"]] = st["step"]["label"]
                cl.user_session.set("labels", labels)
            return st
        if not _was_reset(r):
            log.warning("step state: HTTP %s", r.status_code)
    except httpx.HTTPError as e:
        log.warning("step state failed: %s", e)
    return None


async def _show_state():
    """Show what changed since the last look: a newly open step, the note that
    the student waits for the teacher, or the end of the lab. Call with the lock."""
    st = await _get_state()
    if st is None:
        return
    last = cl.user_session.get("last_current")
    cl.user_session.set("last_current", st["current"])
    awaiting = cl.user_session.get("awaiting_output")
    if awaiting is not None and not (st.get("open") and st["step"]["n"] == awaiting):
        # Waiting for this step's output, but it isn't open any more (a question
        # was added, the teacher moved the student): stop waiting, and say why.
        cl.user_session.set("awaiting_output", None)
        label = _label(awaiting)
        why = _t("why_question" if st.get("quiz_pending") else "why_changed")
        await _say(_t("paste_stopped", label=label, why=why), kind="note", step=awaiting)
    if last is not None and st["current"] < last:
        # The teacher sent the student back. The server's note normally came
        # through the transcript already; without a transcript, say it here.
        if not cl.user_session.get("reset_shown") and not cl.user_session.get("history"):
            await _say(_t("sent_back", label=st.get("current_label") or st["current"]), kind="note")
        _forget_shown()
    cl.user_session.set("reset_shown", False)
    review = cl.user_session.get("in_review")
    if (review is not None and st["current"] == review and st.get("open") and not st.get("waiting_review")
            and not cl.user_session.get("history")):
        # Sent back by the teacher; without a transcript its note can't arrive, so say it here.
        cl.user_session.set("in_review", None)
        await _end_wait("wait_output")
        await _say(_t("output_returned", label=st["current_label"]), kind="returned", step=review,
                   actions=[_paste_again(review)])
    if review is not None and st["current"] > review:
        # The teacher let them past the step whose output didn't match.
        cl.user_session.set("in_review", None)
        await _end_wait("wait_output")
        label = _label(review)
        await _say(_t("step_approved", label=label), kind="result", step=review)
    if cl.user_session.get("quiz_held") and not st.get("quiz_review"):
        # The teacher decided about the quiz answer that waited. The server's note
        # says what (the transcript); without a transcript, say it here.
        cl.user_session.set("quiz_held", False)
        await _end_wait("wait_quiz")
        if not cl.user_session.get("history"):
            await _say(_t("answer_read"), kind="note")
    if st["open"]:
        step = st["step"]
        if cl.user_session.get("shown_step") != step["n"]:
            unlocked = cl.user_session.get("waiting_for") == step["n"]
            cl.user_session.set("shown_step", step["n"])
            cl.user_session.set("waiting_for", None)
            await _send_step(step, unlocked)
    elif st["waiting_teacher"]:
        if cl.user_session.get("waiting_for") != st["current"]:
            cl.user_session.set("waiting_for", st["current"])
            if st["current"] == 1:
                text = _t("first_not_open")
            else:
                text = _t("wait_next", label=st["current_label"])
            await _say(text, kind="note", step=st["current"])
    elif st["finished"] and not cl.user_session.get("finished_note"):
        cl.user_session.set("finished_note", True)
        if cl.user_session.get("exam"):
            await _say(_t("exam_done"), kind="note", step=st["total"] + 1)
        else:
            await _say(f"{_t('lab_done')}\n\n{_t('my_work_offer')}", kind="note", step=st["total"] + 1,
                       actions=[_my_work_button()])


async def _send_step(step: dict, unlocked: bool):
    head = _t("step_opened", label=step["label"]) if unlocked else ""
    how = _t("how_output" if step["needs_output"] else "how_done")
    await _say(f"{head}{step['markdown']}\n\n---\n{how}", kind="step", step=step["n"],
               actions=[_finish_action(step)])


def _paste_again(n: int) -> cl.Action:
    return cl.Action(name="finish", payload={"step": n}, label=_t("btn_paste_again"))


def _finish_action(step: dict) -> cl.Action:
    return cl.Action(name="finish", payload={"step": step["n"]}, label=_t("btn_done", label=step["label"]))


async def _send_finish_button(step: dict):
    """After a new login: the step's text is in the replayed conversation; only
    its button needs to come back."""
    how = _t("resume_how_output" if step["needs_output"] else "resume_how_done")
    await _say(_t("where_you_are", label=step["label"], how=how), record=False,
               actions=[_finish_action(step)])


# Back after this long, the student may have closed what the step needs (resume_card).
RESUME_AFTER_MINUTES = 60


def _ago(at: str) -> str:
    """How long ago a server time (UTC) was, in words; "" for less than RESUME_AFTER_MINUTES."""
    try:
        t = datetime.datetime.fromisoformat(str(at).replace("Z", "")).replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return ""
    now = datetime.datetime.now(datetime.timezone.utc)
    if now - t < datetime.timedelta(minutes=RESUME_AFTER_MINUTES):
        return ""
    days = (now.astimezone().date() - t.astimezone().date()).days
    return _t("ago_hours") if days <= 0 else _t("ago_day") if days == 1 else _t("ago_days", n=days)


async def _resume_card(history: list[dict], st: dict) -> None:
    """Back after a break, in the middle of a lab: where they stopped, and how to
    bring the environment back: the step's `resume:` (exercise.yaml), else a general
    line by the lab's workspace. Not recorded: it is about this visit."""
    if not _on("resume_card") or not st.get("open"):
        return
    ago = _ago(history[-1].get("created_at") or "")
    if not ago:
        return
    codespace = (cl.user_session.get("exercise") or {}).get("workspace") == "codespace"
    how = st["step"].get("resume") or _t("resume_codespace" if codespace else "resume_other")
    await _say(_t("resume_card", ago=ago, label=st["step"]["label"], title=st["step"].get("title") or "", how=how),
               record=False)


@cl.action_callback("finish")
async def on_finish(action: cl.Action):
    await _finish(action.payload["step"], action)


def _label(n: int) -> str:
    """A step's label as the student sees it (its number until it was shown)."""
    return (cl.user_session.get("labels") or {}).get(n, str(n))


async def _finish(n: int, action: cl.Action = None):
    """The student says step n is done: ask for the output when the step checks
    one, send it, and go on to the quiz and the next step."""
    async with cl.user_session.get("lock"):
        st = await _get_state()
        if st is None:
            await cl.Message(content=_t("no_server_retry")).send()
            return
        if not st.get("open") or st["step"]["n"] != n:
            await _not_this_step(st, n)
            return
        if st["step"]["needs_output"]:
            # The next message is the output (on_message). Nothing waits here, so
            # the poller can still interrupt: the teacher may move the student
            # or ask a question meanwhile.
            await _drop_paste_cancel()  # "Done" clicked twice: the button stays only on the newest request
            cl.user_session.set("awaiting_output", n)
            cl.user_session.set("awaiting_action", action)
            cancel = cl.Action(name="cancel_paste", payload={"step": n}, label=_t("opt_cancel"))
            cl.user_session.set("paste_cancel", cancel)
            await _say(_t("paste_here", label=st["step"]["label"]), step=n, actions=[cancel])
            return
        r = await _post_finish(n, "")
        await _after_finish(r, n, action)


async def _drop_paste_cancel() -> None:
    """Take the "Cancel" button off the paste request: it was answered."""
    cancel = cl.user_session.get("paste_cancel")
    cl.user_session.set("paste_cancel", None)
    if cancel is not None:
        await cancel.remove()


@cl.action_callback("cancel_paste")
async def on_cancel_paste(action: cl.Action):
    """"Done" was clicked by mistake: stop waiting for the output. The step
    stays open, with its "Done" button."""
    n = action.payload["step"]
    async with cl.user_session.get("lock"):
        await action.remove()
        cl.user_session.set("paste_cancel", None)
        if cl.user_session.get("awaiting_output") != n:
            return  # sent, or stopped by the teacher, meanwhile
        cl.user_session.set("awaiting_output", None)
        cl.user_session.set("awaiting_action", None)
        await _record({"author": "student", "kind": "text", "step": n, "content": _t("opt_cancel")})
        await _say(_t("cancelled_done", label=_label(n)), step=n)


async def _send_output(n: int, text: str):
    """The message after "Done" (and its paste request) is step n's output."""
    async with cl.user_session.get("lock"):
        action = cl.user_session.get("awaiting_action")
        cl.user_session.set("awaiting_action", None)
        await _after_finish(await _post_finish(n, text), n, action)


async def _post_finish(n: int, output: str):
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(f"{BACKEND}/api/steps/finish", headers=_auth(), json={
                "session_id": cl.user_session.get("session_id"), "step": n,
                "output": output})
        if r.status_code == 200:
            return r.json()
        if not _was_reset(r):
            log.warning("finish step: HTTP %s %s", r.status_code, r.text[:200])
    except httpx.HTTPError as e:
        log.warning("finish step failed: %s", e)
    return None


async def _after_finish(r, n: int, action: cl.Action = None):
    """Tell the student how it went; on success, the quiz and the next step.
    Call with the lock."""
    label = _label(n)
    if r is None:
        if cl.user_session.get("reset_by_lecturer"):
            await _start_over()
            return
        await cl.Message(content=_t("save_failed")).send()
        return
    if r["status"] == "missing":
        # The hints would give the expected output away; the teacher sees them.
        # (Unless the lecturer turned notice_tries on: then what the failed checks looked for.)
        cl.user_session.set("in_review", n)
        text = _t("output_mismatch", label=label)
        if r.get("looked_for"):
            text += "\n\n" + _t("looked_for", lines="\n".join(f"- {h}" for h in r["looked_for"]))
        await _say(text, kind="result", step=n, actions=[_paste_again(n)])
        await _end_wait("wait_output")
        cl.user_session.set("wait_output", await _Progress("output").start())
        return
    if r["status"] != "done":
        await _not_this_step(r["state"], n)
        await _show_state()  # e.g. moved meanwhile: show the step they are on
        return
    if action is not None:
        await action.remove()
    cl.user_session.set("in_review", None)
    await _end_wait("wait_output")
    note = _t("output_ok") if r.get("ok") else ""
    if r.get("quiz"):
        note += _t("quiz_next")
    if r.get("exam"):
        # An exam (backend/exam.py): the output is recorded, with no word on
        # whether it matched. (The lecturer may have made it one after this chat opened.)
        if not cl.user_session.get("exam"):
            cl.user_session.set("exam", True)
            await _offer_my_work()
        if r.get("recorded"):
            await _say(_t("output_recorded_exam", label=label, note=note), kind="result", step=n)
        else:
            await _say(_t("step_done", label=label, note=note), kind="result", step=n)
    else:
        await _say(_t("step_done", label=label, note=note), kind="result", step=n)
    await _ask_pending_probes()
    await _show_state()


async def _not_this_step(st: dict, n: int):
    label = _label(n)
    if st.get("finished"):
        text = _t("exam_all_done" if cl.user_session.get("exam") else "all_done")
    elif st.get("quiz_pending"):
        text = _t("answer_first")
    elif st.get("quiz_review"):
        text = _t("answer_waiting")
    elif st.get("waiting_teacher"):
        text = _t("not_open_yet", label=st["current_label"])
    else:
        text = _t("already_done", label=label, current=st.get("current_label"))
    offer = st.get("finished") and not cl.user_session.get("exam")
    await _say(text, actions=[_my_work_button()] if offer else None)


async def _poll(session_id: str, token: str):
    """Every 2 seconds: the server's notes (the teacher moved the student,
    withdrew a question, answered one), the questions asked, and (class-paced)
    a step the teacher just opened. Pauses while the browser is disconnected
    and ends when Chainlit drops the session (a reload starts a new one)."""
    session = cl.context.session
    looks = 0
    try:
        while True:
            if WebsocketSession.get_by_id(session.id) is None:
                return
            dead = cl.user_session.get("dead_socket")
            if dead is not None:
                if session.socket_id == dead:
                    await asyncio.sleep(2)
                    continue
                # Reconnected: Chainlit cleared any open question on screen.
                cl.user_session.set("dead_socket", None)
                _interrupt_pick()
            try:
                looks += 1
                if looks % SWITCHES_EVERY == 0:
                    await _load_switches()
                async with cl.user_session.get("lock"):
                    await _sync_others()
                    if cl.user_session.get("in_review") is not None:
                        await _show_state()  # "the teacher approved" before that step's quiz
                    await _ask_pending_probes()
                    if cl.user_session.get("paced"):
                        await _show_state()
            except Exception as e:
                log.warning("[poll] %s", e)
            if cl.user_session.get("reset_by_lecturer"):
                await _start_over()
                return
            await asyncio.sleep(2)
    except asyncio.CancelledError:
        pass  # chat ended; stop polling cleanly


# --- questions the chat asks the student (backend/open_questions.py) ----------------
# A quiz question after a step, or one the teacher sent. It is shown once and
# stays open without locking the chat: the student answers in the chat when
# ready, and can still ask the teacher something meanwhile. The server says
# whether a message is the answer (exercise.yaml answer_in_chat); when unsure,
# the student is asked. One question at a time, oldest first.

async def _pending_probes() -> list:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(
                f"{BACKEND}/api/probes/pending/{cl.user_session.get('session_id')}", headers=_auth())
    except httpx.HTTPError as e:
        log.warning("[probes] %s", e)
        return []
    _was_reset(r)
    return r.json() if r.status_code == 200 else []


async def _ask_pending_probes():
    """Show the oldest question waiting for the student's answer, once. Call with the lock."""
    probes = await _pending_probes()
    if probes and cl.user_session.get("probe_shown") != probes[0]["id"]:
        cl.user_session.set("probe_shown", probes[0]["id"])
        await _say(_probe_text(probes[0]), kind="quiz")


def _probe_text(probe: dict) -> str:
    head = (_t("quiz_head", step=probe.get("quiz_step")) if probe.get("source") == "quiz"
            else _t("lecturer_asks"))
    parts = f"{_t('quiz_parts', n=probe['parts'])}\n\n" if probe.get("parts") else ""
    return f"{head}\n\n> {probe['body']}\n\n{parts}{_t('answer_here')}"


# An answer waits this long before it is sent, with a button to take it back (question_button).
# Before, not after: once it is graded, taking it back would be a second try.
UNDO_SECONDS = 6


async def _hold_answer() -> str:
    """"send", or what the student chose meanwhile: _CANCEL, or "question"."""
    held = {"go": asyncio.Event(), "done": asyncio.Event(), "choice": "send"}
    cl.user_session.set("held_answer", held)
    note = cl.Message(content=_t("sending_answer", seconds=UNDO_SECONDS), actions=[
        cl.Action(name="hold", payload={"value": v}, label=_t(k))
        for v, k in ((_CANCEL, "opt_cancel"), ("question", "opt_really_question"))])
    await note.send()
    await cl.context.emitter.task_end()  # else the buttons are disabled: the chat counts as busy
    try:
        await asyncio.wait_for(held["go"].wait(), UNDO_SECONDS)
    except asyncio.TimeoutError:
        pass
    cl.user_session.set("held_answer", {**held, "closed": True})
    await note.remove()
    return held["choice"]


def _release_answer() -> None:
    """The held answer was sent (or taken back): a message that waited for it goes on."""
    held = cl.user_session.get("held_answer")
    cl.user_session.set("held_answer", None)
    if held:
        held["done"].set()


@cl.action_callback("hold")
async def on_hold(action: cl.Action):
    held = cl.user_session.get("held_answer")
    if held and not held.get("closed") and not held["go"].is_set():
        held["choice"] = action.payload["value"]
        held["go"].set()


async def _probe_answer(text: str):
    """A message while a question of ours is open: "answered" (sent as its
    answer), "question" (the student's own question), "cancelled" (sent by
    mistake: it goes nowhere, and our question stays open), or None (no question
    is open, or it is the open step's output). POST /api/probes/classify decides;
    on "maybe" the student picks."""
    if not cl.user_session.get("probe_shown"):
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{BACKEND}/api/probes/classify", headers=_auth(),
                                  json={"session_id": cl.user_session.get("session_id"), "text": text})
        d = r.json() if r.status_code == 200 else None
    except httpx.HTTPError as e:
        log.warning("classify answer failed: %s", e)
        d = None
    if not d or d["kind"] in ("none", "step"):
        return None
    if d["kind"] == "maybe":
        question = _t("maybe_answer_q")
        options = [("answer", _t("opt_my_answer")), ("question", _t("opt_my_question")), (_CANCEL, _t("opt_cancel"))]
        chosen = await _pick(question, options, about="probe")
        if chosen == _INTERRUPTED:
            return "answered"  # the question was withdrawn (or the student moved); nothing more to do
        await _record({"author": "tutor", "kind": "text", "content": question},
                      *([{"author": "student", "kind": "text", "content": dict(options)[chosen]}] if chosen else []))
        if chosen == _CANCEL:
            await _say(_t("cancelled_answer"))
            return "cancelled"
        if chosen != "answer":
            return "question"
    try:
        if _on("question_button"):
            choice = await _hold_answer()
            if choice == _CANCEL:
                await _record({"author": "student", "kind": "text", "content": _t("opt_cancel")})
                await _say(_t("cancelled_answer"))
                return "cancelled"
            if choice == "question":
                return "question"
        async with cl.user_session.get("lock"):
            await _answer_probe(d["probe"], text)
            await _ask_pending_probes()
            if cl.user_session.get("paced"):
                await _show_state()
    finally:
        _release_answer()
    return "answered"


@cl.action_callback("keep_answer")
async def on_keep_answer(action: cl.Action):
    """A partly right answer, left as it is (fair_grading)."""
    async with cl.user_session.get("lock"):
        await _drop_keep_button()
        await _record({"author": "student", "kind": "text", "content": _t("btn_keep_answer")})
        await _answer_probe({"id": action.payload["probe"]}, "", keep_first=True)
        await _ask_pending_probes()
        if cl.user_session.get("paced"):
            await _show_state()


async def _drop_keep_button() -> None:
    button = cl.user_session.get("keep_button")
    cl.user_session.set("keep_button", None)
    if button is not None:
        await button.remove()


async def _remind_probe():
    """After answering the student's own question: the question of ours is still open."""
    probes = await _pending_probes()
    if probes and probes[0]["id"] == cl.user_session.get("probe_shown"):
        await _say(_t("remind", body=probes[0]["body"]))


async def _answer_probe(probe: dict, answer: str, keep_first: bool = False):
    """Send the student's answer and show how it went. keep_first: their partly
    right answer stays as it is (fair_grading)."""
    await _end_wait("wait_quiz")
    prog = await _Progress("answer").start()
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(
                f"{BACKEND}/api/probes/answer",
                json={"probe_id": probe["id"], "answer": answer, "keep_first": keep_first},
                headers=_auth(),
            )
    except httpx.HTTPError as e:
        log.warning("probe answer failed: %s", e)
        await prog.done()
        await _say(_t("answer_not_sent"), record=False)
        return
    if r.status_code == 200 and r.json().get("review"):
        # Held for the lecturer: the block stays on its last step until they decide (_show_state).
        await prog.reach_end()
        cl.user_session.set("wait_quiz", prog)
    else:
        await prog.done()
    if r.status_code == 200:
        data = r.json()
        await _drop_keep_button()
        if data.get("missing"):
            # Partly right: the question stays open, and the next answer completes this one.
            keep = cl.Action(name="keep_answer", payload={"probe": probe["id"]}, label=_t("btn_keep_answer"))
            cl.user_session.set("keep_button", keep)
            # "?": the grader couldn't name the part without giving the answer away.
            part = _t("missing_part") if data["missing"] == "?" else f'"{data["missing"].strip(" .")}"'
            await _say(_t("answer_add", missing=part), kind="result", actions=[keep])
            return
        if data.get("exam"):
            # An exam (backend/exam.py): neither a grade nor whether it was right.
            # (The lecturer may have made it one after this chat opened.)
            cl.user_session.set("exam", True)
            await _offer_my_work()
            await _say(_t("answer_recorded_exam"), kind="result")
            return
        grade = _t("grade", grade=data["auto_grade"]) if data.get("auto_grade") is not None else ""
        why = f" — {data['why']}" if data.get("why") else ""
        if data.get("review"):
            # Graded too low to move on by itself (exercise.yaml quiz_review): the
            # teacher lets them continue or asks again; the server's note says which.
            cl.user_session.set("quiz_held", True)
            await _say(_t("answer_saved_review", grade=grade, why=why), kind="result")
        else:
            await _say(_t("answer_saved", grade=grade, why=why), kind="result")
    elif r.status_code == 409:
        await _say(_t("question_closed"), record=False)
    elif _was_reset(r):
        await _start_over()
    else:
        await _say(_t("answer_not_sent"), record=False)

"""What the student chat's switches need from the server (backend/switches.py).

  GET  /api/switches                    the switches, for the dashboard (lecturer)
  POST /api/switches                    turn some on or off (lecturer)
  GET  /api/chat-switches/{session_id}  as they are for this student's exercise
  GET  /api/sheet/{session_id}          the opening message as HTML, for the panel beside the chat
  POST /api/explain                     "Explain simply": a concept in plain words, at once

"Explain simply" keeps nothing of what was asked or answered: not in the messages,
not in the transcript, not in the log. Table explain_uses holds only that it was
used, on which step and when. It never waits for the lecturer, so it is off in
an exam, and it refuses the step's own answer.
"""
import logging
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import db, deps, exercises, my_work, open_questions, pacing, settings, steps, student_llm, switches
from backend import params as param_utils
from backend.sanitize import sanitize

log = logging.getLogger("reins.explain")

router = APIRouter()

# More than this many in an hour is a script, not a student.
MAX_PER_HOUR = 40

_PROMPT = """\
You explain ONE term, command or idea to a student in a {course} course, in plain words.

- The course is in {language}: write in {language}, also when they wrote only an English term.
  Only for a whole sentence in another language, use that language. Keep commands and code
  words in backticks.
- At most about 90 words: what it is, in everyday words; when you use it and why; one tiny
  example. If two things are compared, say when to pick each one.
- The example must not help with THE STEP THEY ARE ON, below: use another program, other names
  and other numbers than the step does, and never write the step's command or its result.
- Assume they were taught it and forgot. Never say that it is simple or that they should know it.
- This button explains ideas only. If they ask what to do, write, choose or answer in their
  exercise, or paste output to check, don't answer it: say in one sentence that for this they
  should ask in the chat, and offer the general idea behind it instead.
- The student must answer these questions alone. If they ask one of them, even in other words,
  say only that this one is theirs to answer and that they can ask about it in the chat, and
  stop there: no hint and no general idea:
{questions}

THE STEP THEY ARE ON (only so that you don't give it away):
{step}
"""


# --- the switches ---------------------------------------------------------------------------

def _usage() -> dict[str, int]:
    with db.conn() as c:
        r = c.execute("SELECT COUNT(*) AS n, COUNT(DISTINCT session_id) AS s FROM explain_uses").fetchone()
    return {"times": r["n"], "students": r["s"]}


@router.get("/switches")
def get_switches(teacher: dict = Depends(deps.require_teacher)):
    return {"switches": switches.overview(), "explain_uses": _usage()}


class SwitchesRequest(BaseModel):
    changes: dict[str, bool]


@router.post("/switches")
def set_switches(req: SwitchesRequest, teacher: dict = Depends(deps.require_teacher)):
    try:
        switches.set_many(req.changes, teacher.get("id"))
    except KeyError as e:
        raise HTTPException(422, f"Unknown switch {e}")
    return get_switches(teacher)


def _exercise(s: dict[str, Any]) -> dict[str, Any]:
    try:
        return exercises.get(s["exercise"])
    except KeyError:
        raise HTTPException(404, "Unknown exercise")


@router.get("/chat-switches/{session_id}")
def chat_switches(session_id: str, user: dict = Depends(deps.current_user)):
    s = deps.require_owns_session(session_id, user)
    return switches.for_exercise(_exercise(s))


@router.get("/sheet/{session_id}")
def sheet(session_id: str, user: dict = Depends(deps.current_user)):
    """The exercise's opening message (its brief; in an exam, the formula sheet),
    with this student's own values, as HTML with no raw HTML let through."""
    s = deps.require_owns_session(session_id, user)
    ex = _exercise(s)
    try:
        values = (exercises.variant(s["exercise"], s["variant"]) or {}).get("params") or {}
    except KeyError:
        values = {}
    text = param_utils.substitute_brief(ex.get("brief_md") or "", values, ex.get("param_labels") or [])
    he = pacing.hebrew(ex)
    title = (ex.get("title_he") if he else None) or ex["title_en"]
    return {"title": title, "lang": "he" if he else "en", "html": my_work.markdown_html(text)}


# --- "Explain simply" --------------------------------------------------------------------------

class ExplainRequest(BaseModel):
    session_id: str
    concept: str = Field(max_length=600)


@router.post("/explain")
async def explain(req: ExplainRequest, user: dict = Depends(deps.current_user)):
    s = deps.require_owns_session(req.session_id, user)
    ex = _exercise(s)
    if not switches.on("explain_simply", ex):
        raise HTTPException(403, "This button is off.")
    concept = req.concept.strip()
    if not concept:
        raise HTTPException(422, "Nothing to explain")
    with db.conn() as c:
        used = c.execute("SELECT COUNT(*) AS n FROM explain_uses WHERE session_id = ? "
                         "AND at >= datetime('now', '-1 hour')", (req.session_id,)).fetchone()["n"]
        if used >= MAX_PER_HOUR:
            raise HTTPException(429, "Too many in one hour")
        step = steps.current_step(req.session_id) if steps.steps_of(ex) else None
        c.execute("INSERT INTO explain_uses (session_id, step) VALUES (?, ?)", (req.session_id, step))
    waiting = [q["body"] for q in open_questions.pending(req.session_id)] + [
        q["body"] for q in pacing.held_quiz(req.session_id)]
    lab = steps.steps_of(ex)
    now = f"{lab[step - 1].get('title', '')}\n{lab[step - 1].get('text', '')}" if step and step <= len(lab) else "(none)"
    system = _PROMPT.format(course=ex.get("course_name") or ex["title_en"], step=now[:6000],
                            language="Hebrew" if pacing.hebrew(ex) else "English",
                            questions="\n".join(f"  - {q}" for q in waiting) or "  (none now)")

    async def gen():
        try:
            async for tok in student_llm.stream_chat(system, [{"role": "user", "content": sanitize(concept)}]):
                yield tok
        except (httpx.HTTPStatusError, httpx.RequestError, student_llm.MissingKey) as e:
            from backend.routes.ask import llm_error  # ask imports review and more; only needed here
            yield llm_error(e, student_llm.NAME, pacing.hebrew(ex))
        else:
            settings.note_llm(True)

    return StreamingResponse(gen(), media_type="text/plain")

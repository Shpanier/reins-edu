"""The lecturer sends students the exact answer.

For any step of a class-paced lab or exam, the lecturer can send one student,
chosen students, or the whole class one of four things:

  question   the model answer of one of the step's questions (teacher.yaml `quiz`)
  result     what a correct result of the step looks like: the answer in words
             (`expected`) and the output the step's commands print (`expected_output`)
  solution   the step's guided solution (teacher.yaml `solution`): what to do, in
             order, with the code and its output; its notes for the lecturer
             (`mistakes`, `say_in_class`) are never sent
  text       the lecturer's own text

The dashboard composes the text from the package (options), the lecturer may
edit it, and send() delivers it. The text may hold @-references to a variant
parameter, as in the brief (backend/params.py), and each student gets their
own values. Each student's chat shows it as an answer card: its first line is
"💬 **תשובה מהמרצה**…" (public/reins-chat.js). It goes into the session's
messages too, so the tutor knows what the student was given. Every send is
recorded (table sent_answers): the dashboard flags it on the student's card and
in reports. It changes no grade: the lecturer decides when grading.
"""
from typing import Any, Optional

from backend import db, exercises, pacing, steps, transcript
from backend import params as param_utils

KINDS = ("question", "result", "solution", "text")


def _code(text: str, lang: str = "") -> str:
    body = (text or "").rstrip("\n")
    fence = "````" if "```" in body else "```"
    return f"{fence}{lang}\n{body}\n{fence}"


def render_result(st: dict[str, Any]) -> str:
    """A correct result of the step: the answer in words, and the output its commands print."""
    parts = []
    if str(st.get("expected") or "").strip():
        parts.append(str(st["expected"]).strip())
    if str(st.get("expected_output") or "").strip():
        parts.append(_code(str(st["expected_output"]), "text"))
    return "\n\n".join(parts)


def render_solution(sol: Any) -> str:
    """The guided solution's actions, numbered: what to do, the code, why, and what it prints.
    Its notes for the lecturer (`mistakes`, `say_in_class`) are left out."""
    if not isinstance(sol, dict):
        return ""
    out = []
    for n, item in enumerate(sol.get("path") or [], 1):
        if not isinstance(item, dict) or not str(item.get("do") or "").strip():
            continue
        # A bold number, not a Markdown list: a code block between two actions would end the list.
        block = [f"**{n}.** {str(item['do']).strip()}"]
        if str(item.get("code") or "").strip():
            block.append(_code(str(item["code"])))
        if str(item.get("why") or "").strip():
            block.append(str(item["why"]).strip())
        if str(item.get("output") or "").strip():
            block.append(_code(str(item["output"]), "text"))
        out.append("\n\n".join(block))
    return "\n\n".join(out)


def options(ex: dict[str, Any]) -> list[dict[str, Any]]:
    """What can be sent for each step, for the dashboard's dialog."""
    out = []
    for n, st in enumerate(steps.steps_of(ex), 1):
        questions = [{"i": i, "q": str(q.get("q") or ""), "answer": str(q.get("answer") or "")}
                     for i, q in enumerate(st.get("quiz") or []) if isinstance(q, dict)]
        out.append({
            "n": n,
            "label": pacing.label(ex, n),
            "title": str(st.get("title") or ""),
            "questions": questions,
            "result": render_result(st),
            "solution": render_solution(st.get("solution")),
        })
    return out


def head(ex: dict[str, Any], kind: str, n: Optional[int], question: str = "") -> str:
    """The answer card's first line (the chat styles a message that starts so)."""
    he = pacing.hebrew(ex)
    lbl = pacing.label(ex, n) if n else ""
    if he:
        first = "💬 **תשובה מהמרצה**"
        if kind == "question" and question:
            return f"{first} לשאלה על שלב {lbl}: «{question.strip()}»"
        if kind == "result":
            return f"{first}: התוצאה הנכונה של שלב {lbl}"
        if kind == "solution":
            return f"{first}: הפתרון של שלב {lbl}"
        return f"{first} על שלב {lbl}" if lbl else first
    first = "💬 **Answer from your teacher**"
    if kind == "question" and question:
        return f"{first} to the question on step {lbl}: “{question.strip()}”"
    if kind == "result":
        return f"{first}: the correct result of step {lbl}"
    if kind == "solution":
        return f"{first}: the solution of step {lbl}"
    return f"{first} on step {lbl}" if lbl else first


def recipients(exercise_id: str, session_ids: Optional[list[str]] = None, user_ids: Optional[list[int]] = None,
               course_id: Optional[str] = None, whole_class: bool = False) -> list[dict[str, Any]]:
    """The sessions to send to: the given sessions, each given student's latest
    session on the exercise, or (whole_class) every student of the course who has
    one. Never a session the lecturer reset, and one session per student."""
    where = ["s.exercise = ?", "s.reset_at IS NULL"]
    args: list[Any] = [exercise_id]
    if whole_class:
        where += ["COALESCE(s.course_id, '') = ?", "u.role = 'student'"]
        args.append(course_id or "")
    else:
        picks = []
        if session_ids:
            picks.append(f"s.id IN ({','.join('?' * len(session_ids))})")
            args += list(session_ids)
        if user_ids:
            picks.append(f"s.user_id IN ({','.join('?' * len(user_ids))})")
            args += [int(u) for u in user_ids]
        if not picks:
            return []
        where.append("(" + " OR ".join(picks) + ")")
    with db.conn() as c:
        rows = c.execute(
            "SELECT s.id, s.user_id, s.mode, s.variant, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE " + " AND ".join(where) + " ORDER BY s.last_active_at DESC", args).fetchall()
    seen, out = set(), []
    for r in rows:
        if r["user_id"] in seen:
            continue
        seen.add(r["user_id"])
        out.append(dict(r))
    return out


def send(exercise_id: str, n: Optional[int], kind: str, text: str, sessions: list[dict[str, Any]],
         by: Optional[int] = None, question: str = "", auto: bool = False) -> dict[str, Any]:
    """Deliver the answer to each session. Returns {"sent", "skipped", "students"}:
    skipped = sessions of an exercise that keeps no chat transcript (it is still
    in their messages and recorded). auto: the plan sent it, for a step it skipped
    (backend/plans.py)."""
    if kind not in KINDS:
        raise ValueError(f"Unknown kind {kind!r} (use {', '.join(KINDS)})")
    body = (text or "").strip()
    if not body:
        raise ValueError("Nothing to send (empty answer)")
    ex = exercises.get(exercise_id)
    total = len(steps.steps_of(ex))
    if n is not None and not 1 <= n <= total:
        raise ValueError(f"No step {n} (the exercise has {total})")
    if kind == "question" and not question.strip():
        raise ValueError("A question's answer needs the question")
    first = head(ex, kind, n, question)
    labels = ex.get("param_labels") or []
    keep = transcript.enabled(ex)
    sent = skipped = 0
    names = []
    for s in sessions:
        try:
            values = (exercises.variant(exercise_id, s["variant"]) or {}).get("params") or {}
        except KeyError:
            values = {}
        note = f"{first}\n\n{param_utils.substitute_brief(body, values, labels)}"
        with db.conn() as c:
            c.execute("INSERT INTO messages (session_id, role, body, mode_at_time, answer_level) "
                      "VALUES (?, 'assistant', ?, ?, 'sent')", (s["id"], note, s["mode"]))
            c.execute("INSERT INTO sent_answers (session_id, exercise, step, kind, question, text, sent_by, auto) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (s["id"], exercise_id, n, kind, question or None, note, by, 1 if auto else 0))
        if keep:
            transcript.record(s["id"], "tutor", note, kind="text", origin="server")
            sent += 1
        else:
            skipped += 1
        names.append(s.get("username"))
    return {"sent": sent, "skipped": skipped, "students": names}


def sent_for(session_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """What each session was sent, newest first: {session_id: [{step, label, kind, at}]}."""
    if not session_ids:
        return {}
    with db.conn() as c:
        rows = c.execute(
            f"SELECT session_id, exercise, step, kind, question, auto, created_at FROM sent_answers "
            f"WHERE session_id IN ({','.join('?' * len(session_ids))}) ORDER BY id DESC", session_ids).fetchall()
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        try:
            lbl = pacing.label(exercises.get(r["exercise"]), r["step"]) if r["step"] else ""
        except KeyError:
            lbl = str(r["step"] or "")
        out.setdefault(r["session_id"], []).append(
            {"step": r["step"], "label": lbl, "kind": r["kind"], "question": r["question"],
             "auto": bool(r["auto"]), "at": r["created_at"]})
    return out

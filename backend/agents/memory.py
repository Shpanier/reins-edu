"""Conversation memory for the agents — explicit context threading.

Deterministic: instead of an embeddings store, we read the per-session
transcript and prior probes straight from SQLite and hand them to the agent
task. Everything that leaves for the model is PII-scrubbed first via the
existing `sanitize`.

A lab or exam with steps runs far longer than a window of the last messages:
by step 7 the last 40 messages no longer reach step 3. For such a session the
memory follows the steps (step_context): the step the student is on, in full;
a digest of every earlier step, built from the record with no model call
(done or skipped, whether its output passed its checks, the questions asked in
it, the answers to its quiz questions and their grades, what the lecturer sent);
and the last few messages from before the step began. An exercise without
steps keeps the window of the last messages.

In an exam (backend/exam.py) the student is never told whether an output passed
its checks, nor a grade. So the digest anything student-facing reads (the direct
chat, the drafts of answers, the questions it suggests) says only that an output
was recorded, and quotes the student's quiz answers without their grades. Only
the lecturer's own uses (the reviewer's recommended grade) pass lecturer=True
and get it all.
"""
import json
from typing import Any, Optional

from backend import db, transcript
from backend.sanitize import sanitize

STEP_KEEP = 120        # the latest messages of the current step kept in full
STEP_CHARS = 30_000    # ... and at most this many characters of them
BEFORE_STEP = 6        # messages from just before the current step began
BODY_MAX = 1_500       # a longer message (a pasted output) keeps its head and its tail


def session_transcript(session_id: str, limit: int = 40, lecturer: bool = False) -> str:
    """Recent conversation for a session as '[role] body' lines, oldest first.

    For an exercise with steps: the digest of the earlier steps and the
    conversation from just before the current step on (step_context). Else
    the last `limit` messages, mirroring the history query in routes/ask.py.
    Sanitized, so it is safe to send to the cloud model.
    """
    ctx = step_context(session_id, lecturer=lecturer)
    if ctx is not None:
        lines = [f"[{m['role']}] {m['content']}" for m in ctx["messages"]]
        return sanitize(ctx["digest"] + "\n\n## The conversation, from just before this step on\n"
                        + ("\n".join(lines) if lines else "(none yet)"))
    # Since the session last started over (the teacher sent it back to the first step).
    since = transcript.restarted_at(session_id)
    with db.conn() as c:
        rows = c.execute(
            "SELECT role, body FROM messages WHERE session_id = ? "
            + ("AND created_at >= ? " if since else "")
            + "ORDER BY created_at DESC LIMIT ?",
            (session_id, since, limit) if since else (session_id, limit),
        ).fetchall()
    if not rows:
        return "(no conversation yet)"
    lines = [f"[{r['role']}] {r['body']}" for r in reversed(rows)]
    return sanitize("\n".join(lines))


def prior_probes(session_id: str) -> list[str]:
    """Bodies of probes already sent for this session (any status).

    The probe agent is told to NOT repeat these, so 'Suggest more' yields fresh
    questions instead of the same ones each time.
    """
    with db.conn() as c:
        rows = c.execute(
            "SELECT body FROM probes WHERE session_id = ? ORDER BY sent_at DESC",
            (session_id,),
        ).fetchall()
    return [sanitize(r["body"]) for r in rows]


# --- what was already tried on this step -------------------------------------------------------

TRIES_OUTPUT_MAX = 1_200   # of the last output that wasn't accepted


def tries_block(session_id: str, ex: Optional[dict[str, Any]]) -> str:
    """For the tutor (backend/switches.py, notice_tries): the outputs pasted for the step
    the student is on that weren't accepted, which the conversation doesn't hold. Empty
    when there are none, and in an exam (where no output is ever turned down)."""
    from backend import exam, pacing, steps  # lazy, as below
    if not ex or not pacing.is_paced(ex) or exam.enabled(ex):
        return ""
    cur = steps.current_step(session_id)
    if cur > len(steps.steps_of(ex)):
        return ""
    since = transcript.restarted_at(session_id)
    with db.conn() as c:
        last = c.execute(
            "SELECT answer, missing, created_at FROM step_checks WHERE session_id = ? AND step = ? "
            "AND status IN ('waiting', 'returned') " + ("AND created_at >= ? " if since else "")
            + "ORDER BY id DESC LIMIT 1", (session_id, cur, since) if since else (session_id, cur)).fetchone()
        if last is None:
            return ""
        times = c.execute(
            "SELECT COUNT(*) AS n FROM chat_transcript WHERE session_id = ? AND author = 'student' "
            "AND kind = 'output' AND step = ?" + (" AND created_at >= ?" if since else ""),
            (session_id, cur, since) if since else (session_id, cur)).fetchone()["n"]
    try:
        lacked = [str(m) for m in json.loads(last["missing"] or "[]")]
    except ValueError:
        lacked = []
    lines = [f"OUTPUT THEY PASTED FOR STEP {pacing.label(ex, cur)} THAT WASN'T ACCEPTED "
             f"(sent {max(1, times)} time(s); this is the latest):",
             _clip(last["answer"], TRIES_OUTPUT_MAX)]
    if lacked:
        lines.append("What the check looked for and didn't find: " + "; ".join(_short(m, 100) for m in lacked) + ".")
    lines.append("Use it to find what is really wrong now. Don't write the expected output for them.")
    return sanitize("\n".join(lines))


# --- memory that follows the steps ------------------------------------------------------------

def _clip(text: str, n: int = BODY_MAX) -> str:
    text = (text or "").strip()
    if len(text) <= n:
        return text
    half = n // 2
    return f"{text[:half]}\n[…]\n{text[-half:]}"


def _short(text: str, n: int) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= n else one[: n - 1] + "…"


def step_context(session_id: str, lecturer: bool = False) -> Optional[dict[str, Any]]:
    """For a session of an exercise with steps: {"digest", "messages", "step"}:
    where the student is and a digest of every earlier step (text), and the
    messages from just before the current step on ([{role, content}], oldest
    first, long ones clipped). None for an exercise without steps. In an exam,
    unless lecturer: no check outcomes and no grades (see the module's doc)."""
    from backend import exam, exercises, pacing, plans, steps  # lazy: they import agents' neighbours
    with db.conn() as c:
        s = c.execute("SELECT exercise FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if s is None:
        return None
    try:
        ex = exercises.get(s["exercise"])
    except KeyError:
        return None
    lab = steps.steps_of(ex)
    if not lab:
        return None
    hide = exam.enabled(ex) and not lecturer   # what an exam never tells the student
    total = len(lab)
    since = transcript.restarted_at(session_id)
    cur = steps.current_step(session_id)
    after = "AND created_at >= ? " if since else ""
    args = (session_id, since) if since else (session_id,)
    with db.conn() as c:
        passed = c.execute(
            "SELECT step, status, missing, COALESCE(decided_at, created_at) AS at FROM step_checks "
            f"WHERE session_id = ? AND status IN ('approved', 'skipped') {after}ORDER BY id", args).fetchall()
        msgs = c.execute(
            f"SELECT role, body, created_at FROM messages WHERE session_id = ? AND trim(body) != '' {after}"
            "ORDER BY created_at, id", args).fetchall()
        quiz = c.execute(
            "SELECT quiz_step, body, answer, auto_grade, override_grade FROM probes "  # probes keep sent_at
            f"WHERE session_id = ? AND quiz_step IS NOT NULL {after.replace('created_at', 'sent_at')}ORDER BY id",
            args).fetchall()
        sent = c.execute(
            f"SELECT step, kind, auto FROM sent_answers WHERE session_id = ? {after}ORDER BY id", args).fetchall()
    out = plans.out_steps(session_id)

    # When each step ended (its latest passing row), and so when each began.
    ended: dict[int, Any] = {}
    for r in passed:
        ended[r["step"]] = r
    def start_of(k: int) -> Optional[str]:
        before = [ended[j]["at"] for j in ended if j < k]
        return max(before) if before else None

    lines = []
    if cur > total:
        lines.append(f"## Where the student is\nEvery step is done ({total} steps).")
    else:
        lines.append(f"## Where the student is\nStep {pacing.label(ex, cur)} of {total}: {lab[cur - 1].get('title', '')}.")
    digest = []
    for k in range(1, min(cur, total + 1)):
        st = lab[k - 1]
        bits = []
        row = ended.get(k)
        if k in out:
            bits.append("taken out by the lecturer" + (": its result was sent" if out[k]["mode"] == "skipped" else ""))
        elif row is None:
            bits.append("not done")
        elif row["status"] == "skipped":
            bits.append("the lecturer moved the student past it")
        elif hide:
            bits.append("done" + (" (its output was recorded)" if pacing.output_rules(st) else ""))
        else:
            bits.append("done")
            rules = pacing.output_rules(st)
            if rules:
                try:
                    lacked = json.loads(row["missing"]) if row["missing"] else []
                except ValueError:
                    lacked = []
                bits.append("its output lacked: " + "; ".join(_short(str(m), 80) for m in lacked)
                            if lacked else "its output passed the checks")
        begin, end = start_of(k), row["at"] if row is not None else None
        asked = [m["body"] for m in msgs if m["role"] == "user"
                 and (begin is None or m["created_at"] >= begin) and (end is None or m["created_at"] < end)]
        if asked:
            bits.append(f"{len(asked)} question(s) asked, e.g. " + "; ".join(f"“{_short(q, 90)}”" for q in asked[:2]))
        for q in quiz:
            if q["quiz_step"] == k:
                grade = q["override_grade"] if q["override_grade"] is not None else q["auto_grade"]
                bits.append(f"quiz “{_short(q['body'], 80)}” answered “{_short(q['answer'] or '(no answer)', 120)}”"
                            + (f" ({grade}/2)" if grade is not None and not hide else ""))
        kinds = [r["kind"] + (" (step taken out)" if r["auto"] else "") for r in sent if r["step"] == k]
        if kinds:
            bits.append("the lecturer sent: " + ", ".join(kinds))
        digest.append(f"- {pacing.label(ex, k)} ({_short(st.get('title', ''), 60)}): " + "; ".join(bits) + ".")
    if digest:
        lines.append("## Earlier steps (a digest from the record, oldest first)\n" + "\n".join(digest))

    # The conversation: the last few messages before the current step began, then all of it.
    begin = start_of(cur) if cur <= total else (max(r["at"] for r in passed) if passed else None)
    before = [m for m in msgs if begin is not None and m["created_at"] < begin][-BEFORE_STEP:]
    now = [m for m in msgs if begin is None or m["created_at"] >= begin]
    left_out = max(0, len(now) - STEP_KEEP)
    now = now[-STEP_KEEP:]
    while len(now) > 1 and sum(len(_clip(m["body"])) for m in now) > STEP_CHARS:
        now = now[1:]
        left_out += 1
    messages = [{"role": m["role"], "content": _clip(m["body"])} for m in before + now]
    if left_out:
        lines.append(f"({left_out} earlier messages of this step are left out.)")
    return {"digest": "\n\n".join(lines), "messages": messages,
            "step": pacing.label(ex, cur) if cur <= total else None}

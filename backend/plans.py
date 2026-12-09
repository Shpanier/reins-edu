"""Taking steps out of a lab or an exam on the fly, knowing which steps depend on which.

A step may say in teacher.yaml (teacher-only: never sent to students or the tutor):

  needs:       the earlier steps it can't do without, and what it uses from each
                 - {step: B2, uses: "the image built in B2"}      (a label, or a step number)
  if_removed:  what taking it out means
                 remove       nothing later needs it: it can simply disappear (the default)
                 send_result  later steps need what it makes: students are moved past it and
                              get its result, so they can go on
                 core         the rest is built on it: it leaves only with the steps that need it
  points:      {output: 7, questions: 6}, its share of the grade (optional)

A plan entry (table step_plans) takes step n out of the path of a class (a course; '' = the
students outside every course) or of one student (every session of theirs in the exercise):

  removed   gone: the student never sees it, and nothing is sent
  skipped   the student is moved past it and gets its result: the guided solution, else the
            correct result, else a note (backend/sent_answers.py, flagged `auto`)

and records how the grade's total treats the step, chosen by the lecturer each time
(points_mode): rescale (the remaining points are scaled to the same total), zero (the step
counts 0 and the most a student can get is lower), full (everyone gets its points).

A student's current step (steps.current_step) passes over the steps out of their path. A student
who is on a step when it leaves is moved to the next step that remains, with a note that stops
what their chat was waiting for. A skipped step's result is sent once, when the student passes it
(now, or later in the lab). Restoring a step puts it back for whoever hasn't passed it yet; nobody
is moved back. A student's own entry wins over their class's for the same step.
"""
from typing import Any, Iterable, Optional

from backend import db, exercises, pacing, steps, transcript

MODES = ("removed", "skipped")
POINTS_MODES = ("rescale", "zero", "full")
IF_REMOVED = ("remove", "send_result", "core")


# --- what the package says --------------------------------------------------------------------

def _ref(ex: dict[str, Any], ref: Any) -> Optional[int]:
    """A step reference (a label like "B2", or a step number) as a step number."""
    st = steps.steps_of(ex)
    if isinstance(ref, int) and not isinstance(ref, bool):
        return ref if 1 <= ref <= len(st) else None
    text = str(ref or "").strip()
    for n, s in enumerate(st, 1):
        if str(s.get("label") or "") == text:
            return n
    return int(text) if text.isdigit() and 1 <= int(text) <= len(st) else None


def _points(st: dict[str, Any]) -> dict[str, int]:
    p = st.get("points") if isinstance(st.get("points"), dict) else {}
    return {"output": int(p.get("output") or 0), "questions": int(p.get("questions") or 0)}


def deps(ex: dict[str, Any]) -> list[dict[str, Any]]:
    """Each step: what it needs, what needs it, what taking it out means, and its points."""
    st = steps.steps_of(ex)
    out = []
    for n, s in enumerate(st, 1):
        needs = []
        for item in s.get("needs") or []:
            ref = item.get("step") if isinstance(item, dict) else item
            m = _ref(ex, ref)
            if m is not None:
                needs.append({"n": m, "label": pacing.label(ex, m),
                              "uses": str(item.get("uses") or "") if isinstance(item, dict) else ""})
        mode = s.get("if_removed") if s.get("if_removed") in IF_REMOVED else "remove"
        out.append({"n": n, "label": pacing.label(ex, n), "title": str(s.get("title") or ""),
                    "needs": needs, "if_removed": mode, "points": _points(s), "used_by": []})
    for d in out:
        for need in d["needs"]:
            out[need["n"] - 1]["used_by"].append(d["n"])
    return out


def deps_problems(ex: dict[str, Any]) -> list[str]:
    """What is wrong with the steps' needs, if_removed and points, as readable lines."""
    problems = []
    for n, s in enumerate(steps.steps_of(ex), 1):
        needs = s.get("needs")
        if needs is not None and not isinstance(needs, list):
            problems.append(f"step {n}: `needs:` must be a list")
            needs = []
        for item in needs or []:
            ref = item.get("step") if isinstance(item, dict) else item
            m = _ref(ex, ref)
            if m is None:
                problems.append(f"step {n}: `needs:` names a step that doesn't exist ({ref!r})")
            elif m >= n:
                problems.append(f"step {n}: `needs:` may only name an earlier step ({ref!r})")
        if s.get("if_removed") is not None and s.get("if_removed") not in IF_REMOVED:
            problems.append(f"step {n}: `if_removed:` must be one of {', '.join(IF_REMOVED)}")
        p = s.get("points")
        if p is not None:
            if not isinstance(p, dict) or set(p) - {"output", "questions"} or any(
                    not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in p.values()):
                problems.append(f"step {n}: `points:` must be {{output: N, questions: N}} with whole numbers")
    return problems


def dependents(ex: dict[str, Any], ns: Iterable[int]) -> set[int]:
    """The steps that need any of ns, directly or through another step (ns not included)."""
    d = deps(ex)
    found: set[int] = set()
    todo = list(ns)
    while todo:
        n = todo.pop()
        for m in d[n - 1]["used_by"] if 1 <= n <= len(d) else []:
            if m not in found:
                found.add(m)
                todo.append(m)
    return found - set(ns)


# --- who has which step out ---------------------------------------------------------------------

def _entries(c, exercise_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in c.execute(
        "SELECT id, course_id, user_id, step, mode, points_mode, created_at FROM step_plans "
        "WHERE exercise = ? AND undone_at IS NULL ORDER BY id", (exercise_id,))]


def entries(exercise_id: str) -> list[dict[str, Any]]:
    """The entries in force for an exercise, oldest first."""
    with db.conn() as c:
        return _entries(c, exercise_id)


def out_for(rows: list[dict[str, Any]], course_id: Optional[str], user_id: Optional[int]) -> dict[int, dict[str, Any]]:
    """{step: entry} out of the path of this student in this class: the class's entries,
    then the student's own (which win)."""
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        if r["user_id"] is None and (r["course_id"] or "") == (course_id or ""):
            out[r["step"]] = r
    for r in rows:
        if user_id is not None and r["user_id"] == user_id:
            out[r["step"]] = r
    return out


def out_steps(session_id: str, c=None) -> dict[int, dict[str, Any]]:
    """{step: entry} out of this session's path ({} when the exercise has no plan)."""
    def read(conn):
        s = conn.execute("SELECT exercise, course_id, user_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if s is None:
            return {}
        rows = _entries(conn, s["exercise"])
        return out_for(rows, s["course_id"], s["user_id"]) if rows else {}
    if c is not None:
        return read(c)
    with db.conn() as conn:
        return read(conn)


def past_out(n: int, out: dict[int, Any]) -> int:
    """Step n, or the first step after it that is still in the path."""
    while n in out:
        n += 1
    return n


# --- what taking steps out would do -----------------------------------------------------------

def impact(ex: dict[str, Any], ns: list[int]) -> dict[str, Any]:
    """Taking these steps out: which steps need them, and which of them are core."""
    d = deps(ex)
    ns = sorted({n for n in ns if 1 <= n <= len(d)})
    need = dependents(ex, ns)
    return {
        "steps": [{"n": n, "label": d[n - 1]["label"], "if_removed": d[n - 1]["if_removed"]} for n in ns],
        "dependents": [{"n": m, "label": d[m - 1]["label"], "title": d[m - 1]["title"],
                        "needs": [x for x in d[m - 1]["needs"] if x["n"] in ns or x["n"] in need]}
                       for m in sorted(need)],
        # Core steps can't be taken out alone: their dependents have to leave with them.
        "core": [n for n in ns if d[n - 1]["if_removed"] == "core"],
        # What each step's package suggests: skipped (send its result) or removed.
        "suggested": {n: "skipped" if d[n - 1]["if_removed"] == "send_result" else "removed" for n in ns},
    }


# --- taking steps out, putting them back ------------------------------------------------------

def _sessions(c, exercise_id: str, course_id: Optional[str], user_ids: Optional[list[int]]) -> list[dict[str, Any]]:
    """The sessions an entry concerns: every student session of the class, or of these students."""
    if user_ids:
        rows = c.execute(
            f"SELECT s.id, s.user_id, s.course_id FROM sessions s WHERE s.exercise = ? AND s.reset_at IS NULL "
            f"AND s.user_id IN ({','.join('?' * len(user_ids))})", (exercise_id, *user_ids)).fetchall()
    else:
        rows = c.execute(
            "SELECT s.id, s.user_id, s.course_id FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.exercise = ? AND s.reset_at IS NULL AND COALESCE(s.course_id, '') = ? AND u.role = 'student'",
            (exercise_id, course_id or "")).fetchall()
    return [dict(r) for r in rows]


def apply(ex: dict[str, Any], ns: list[int], mode: str, points_mode: str, course_id: Optional[str] = None,
          user_ids: Optional[list[int]] = None, by: Optional[int] = None) -> dict[str, Any]:
    """Take steps ns out of the path of a class (course_id) or of these students (user_ids).
    Returns how many students were moved on, and how many results were sent."""
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r} (use {', '.join(MODES)})")
    if points_mode not in POINTS_MODES:
        raise ValueError(f"Unknown points_mode {points_mode!r} (use {', '.join(POINTS_MODES)})")
    total = len(steps.steps_of(ex))
    ns = sorted({int(n) for n in ns})
    if not ns or any(not 1 <= n <= total for n in ns):
        raise ValueError(f"Steps must be 1..{total}")
    eid = ex["exercise_id"]
    with db.conn() as c:
        sessions = _sessions(c, eid, course_id, user_ids)
    before = {s["id"]: steps.current_step(s["id"]) for s in sessions}
    with db.conn() as c:
        for n in ns:
            targets = [(None, u) for u in user_ids] if user_ids else [(course_id or "", None)]
            for cid, uid in targets:
                c.execute(
                    "UPDATE step_plans SET undone_at = CURRENT_TIMESTAMP WHERE exercise = ? AND step = ? "
                    "AND undone_at IS NULL AND " + ("user_id = ?" if uid is not None else
                                                    "user_id IS NULL AND COALESCE(course_id, '') = ?"),
                    (eid, n, uid if uid is not None else cid))
                c.execute("INSERT INTO step_plans (exercise, course_id, user_id, step, mode, points_mode, created_by) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?)", (eid, cid, uid, n, mode, points_mode, by))
    return _settle(ex, sessions, before)


def restore(ex: dict[str, Any], ns: list[int], course_id: Optional[str] = None,
            user_ids: Optional[list[int]] = None) -> dict[str, Any]:
    """Put steps back in the path of a class or of these students. Returns how many entries ended."""
    eid = ex["exercise_id"]
    ns = sorted({int(n) for n in ns})
    ended = 0
    with db.conn() as c:
        for n in ns:
            if user_ids:
                cur = c.execute(
                    f"UPDATE step_plans SET undone_at = CURRENT_TIMESTAMP WHERE exercise = ? AND step = ? "
                    f"AND undone_at IS NULL AND user_id IN ({','.join('?' * len(user_ids))})", (eid, n, *user_ids))
            else:
                cur = c.execute(
                    "UPDATE step_plans SET undone_at = CURRENT_TIMESTAMP WHERE exercise = ? AND step = ? "
                    "AND undone_at IS NULL AND user_id IS NULL AND COALESCE(course_id, '') = ?",
                    (eid, n, course_id or ""))
            ended += cur.rowcount
    return {"restored": ended}


def _settle(ex: dict[str, Any], sessions: list[dict[str, Any]], before: dict[str, int]) -> dict[str, Any]:
    """After a change: a student whose step left is told where they go on; results are sent."""
    moved = sent = 0
    for s in sessions:
        now = steps.current_step(s["id"])
        if now != before.get(s["id"], now):
            transcript.record(s["id"], "system", moved_note(ex, before[s["id"]], now), kind="reset", step=now,
                              origin="server")
            moved += 1
        sent += settle(ex, s["id"])
    return {"students": len(sessions), "moved": moved, "results_sent": sent}


def settle(ex: dict[str, Any], session_id: str) -> int:
    """The session came to steps out of its path: record them as passed, and send the
    results of the skipped ones. Returns how many results were sent."""
    pass_over(session_id)
    return deliver_results(ex, session_id)


def pass_over(session_id: str) -> int:
    """Record the steps out of the path that this session has come to as passed (status
    'skipped', as the lecturer's move forward does), so that putting them back later doesn't
    send the student back to them. Returns how many."""
    out = out_steps(session_id)
    if not out:
        return 0
    count = 0
    with db.conn() as c:
        row = c.execute(f"SELECT MAX(step) AS s FROM step_checks WHERE session_id = ? "
                        f"AND status IN {steps.PASSED_SQL}", (session_id,)).fetchone()
        n = (row["s"] or 0) + 1
        while n in out:
            c.execute("INSERT INTO step_checks (session_id, step, answer, status, delivered, decided_at, forced) "
                      "VALUES (?, ?, '', 'skipped', 1, CURRENT_TIMESTAMP, 1)", (session_id, n))
            count += 1
            n += 1
    return count


def moved_note(ex: dict[str, Any], was: int, now: int) -> str:
    total = len(steps.steps_of(ex))
    he = pacing.hebrew(ex)
    lbl = pacing.label(ex, was)
    if now > total:
        return (f"🧭 **המרצה הוציא את שלב {lbl}.** סיימתם את כל השלבים." if he
                else f"🧭 **Your teacher took step {lbl} out.** You have done every step.")
    nxt = pacing.label(ex, now)
    return (f"🧭 **המרצה הוציא את שלב {lbl}.** ממשיכים בשלב {nxt}." if he
            else f"🧭 **Your teacher took step {lbl} out.** Carry on with step {nxt}.")


def deliver_results(ex: dict[str, Any], session_id: str) -> int:
    """Send this session the result of every skipped step it has passed and wasn't sent yet."""
    from backend import sent_answers  # sent_answers doesn't import plans; avoids a cycle at import
    out = out_steps(session_id)
    todo = [n for n, e in out.items() if e["mode"] == "skipped"]
    if not todo:
        return 0
    cur = steps.current_step(session_id)
    with db.conn() as c:
        done = {r["step"] for r in c.execute(
            "SELECT step FROM step_checks WHERE session_id = ? AND status = 'approved'", (session_id,))}
        given = {r["step"] for r in c.execute(
            "SELECT step FROM sent_answers WHERE session_id = ? AND auto = 1", (session_id,))}
        s = c.execute("SELECT s.id, s.user_id, s.mode, s.variant, u.username FROM sessions s "
                      "JOIN users u ON u.id = s.user_id WHERE s.id = ?", (session_id,)).fetchone()
    count = 0
    for n in sorted(todo):
        if n >= cur or n in done or n in given:
            continue
        kind, text = result_of(ex, n)
        sent_answers.send(ex["exercise_id"], n, kind, text, [dict(s)], auto=True)
        count += 1
    return count


def result_of(ex: dict[str, Any], n: int) -> tuple[str, str]:
    """What a student gets for a skipped step: (kind, text)."""
    from backend import sent_answers
    st = steps.steps_of(ex)[n - 1]
    he = pacing.hebrew(ex)
    lead = ("השלב הזה הוצא מהתרגיל, ושאר השלבים צריכים את מה שהוא בונה. הנה מה שעושים בו, כדי שתוכלו להמשיך."
            if he else "This step was taken out, and the steps after it need what it makes. Here is what it does, "
                       "so you can go on.")
    solution = sent_answers.render_solution(st.get("solution"))
    if solution:
        return "solution", f"{lead}\n\n{solution}"
    result = sent_answers.render_result(st)
    if result:
        return "result", f"{lead}\n\n{result}"
    return "text", ("השלב הזה הוצא מהתרגיל. אין בו מה לעשות." if he else "This step was taken out: nothing to do in it.")


# --- the grade's total ------------------------------------------------------------------------

def grading(ex: dict[str, Any], out: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """The points of a student's path: the package's total, the steps out of it and how each
    counts, the most points still possible, and the factor that scales them back to the total."""
    d = deps(ex)
    total = sum(x["points"]["output"] + x["points"]["questions"] for x in d)
    rescaled = zeroed = granted = 0
    gone = []
    for n, e in sorted(out.items()):
        if not 1 <= n <= len(d):
            continue
        pts = d[n - 1]["points"]["output"] + d[n - 1]["points"]["questions"]
        gone.append({"n": n, "label": d[n - 1]["label"], "mode": e["mode"], "points_mode": e["points_mode"],
                     "points": pts})
        if e["points_mode"] == "rescale":
            rescaled += pts
        elif e["points_mode"] == "zero":
            zeroed += pts
        else:
            granted += pts
    counted = total - rescaled
    return {
        "total": total,
        "out": gone,
        # Points a student can still earn by doing the steps.
        "possible": total - rescaled - zeroed - granted,
        # Points given to everyone for steps out with "full".
        "granted": granted,
        # Multiply earned (+ granted) points by this to get the grade out of the total.
        "scale": round(total / counted, 4) if counted else 1.0,
    }

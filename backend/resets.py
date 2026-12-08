"""The lecturer's reset of a student's work in an exercise: the student starts
the exercise from scratch, as a new student would, and never sees the work
from before the reset again. The lecturer still does.

In the dashboard: the "Reset" button on a student's card (one student), and
the reset dialog, opened from the class page or from the exercise's card in
the Exercises tab (one student, or the whole class: every student of a course
with work in the exercise). API: routes/resets.py.

What a reset does:
- Nothing is deleted. The student's sessions in the exercise are marked reset
  (sessions.reset_at, reset_by): their chat, transcript, steps, answers and
  grades, submissions, terminal and exam logs all stay on the server. The
  lecturer opens them from the reset dialog ("Earlier work"), and reports and
  attendance still count them.
- The student sees none of it. A reset session is never resumed
  (routes/sessions.py), and every request of the student's about it is refused
  with 410 (deps.require_owns_session), so no client can show it: no replay,
  no "earlier chat", no "My work" download. The next sign-in opens a new
  session: the briefing and the first step, with an empty chat. A chat that
  is open finds out within seconds, says so and opens the new session
  (student_app/app.py).
- What still waited in it closes: a question for the lecturer (deleted, with
  no note), a question the chat asked the student (withdrawn), an output or a
  quiz answer waiting for the lecturer.
- The whole class: in a class-paced lab the course's open steps also go back
  to the lab's start (exercise.yaml open_steps).

The existing "back to step 1" (backend/steps.py reset_to) is different: the
student keeps the same session and can open the chat from before it.
"""
from typing import Any, Iterable, Optional

from backend import db, pacing, steps

EARLIER_MAX = 500  # how many reset sessions the dialog lists


def _marks(values: list) -> str:
    return ",".join("?" * len(values))


def overview(ex: dict[str, Any]) -> dict[str, Any]:
    """What the reset dialog shows: the students with work in the exercise now
    (each one's latest session, by course; '' = students outside every course,
    and the step they are on, in a lab with steps) and the work reset earlier."""
    eid = ex["exercise_id"]
    total = len(steps.steps_of(ex))
    with db.conn() as c:
        names = {r["course_id"]: r["name"] for r in c.execute("SELECT course_id, name FROM courses")}
        live = c.execute(
            "SELECT s.id, s.user_id, u.username, COALESCE(s.course_id, '') AS course_id, s.started_at, "
            "s.last_active_at FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.exercise = ? AND s.reset_at IS NULL AND u.role = 'student' "
            "ORDER BY s.last_active_at", (eid,)).fetchall()
        earlier = c.execute(
            "SELECT s.id AS session_id, s.user_id, u.username, COALESCE(s.course_id, '') AS course_id, "
            "s.exercise, s.variant, s.mode, s.started_at, s.last_active_at, s.reset_at, "
            "t.username AS reset_by FROM sessions s JOIN users u ON u.id = s.user_id "
            "LEFT JOIN users t ON t.id = s.reset_by "
            "WHERE s.exercise = ? AND s.reset_at IS NOT NULL AND u.role = 'student' "
            "ORDER BY s.reset_at DESC, s.last_active_at DESC LIMIT ?", (eid, EARLIER_MAX)).fetchall()
    by_course: dict[str, dict[int, Any]] = {}
    for r in live:  # oldest first: the latest session of each student wins
        by_course.setdefault(r["course_id"], {})[r["user_id"]] = r
    courses = []
    for cid in sorted(by_course, key=lambda k: (k == "", names.get(k, k).lower())):
        students = []
        for r in sorted(by_course[cid].values(), key=lambda r: r["username"].lower()):
            students.append({
                "user_id": r["user_id"], "username": r["username"], "session_id": r["id"],
                "started_at": r["started_at"], "last_active_at": r["last_active_at"],
                "step": min(steps.current_step(r["id"]), total + 1) if total else None,
            })
        courses.append({"course_id": cid, "name": names.get(cid, ""), "students": students})
    return {
        "exercise_id": eid, "steps": total, "paced": pacing.is_paced(ex),
        "courses": courses,
        "earlier": [{**dict(r), "course_name": names.get(r["course_id"], "")} for r in earlier],
    }


def reset(ex: dict[str, Any], *, user_ids: Iterable[int] = (), session_ids: Iterable[str] = (),
          course_id: Optional[str] = None, by: Optional[int] = None) -> dict[str, Any]:
    """Reset students' work in the exercise: the students named (user_ids, or
    the students of session_ids), or, with course_id, the whole class (every
    student of that course with work in the exercise; '' = outside every
    course). Every session of theirs in the exercise not reset yet is marked
    reset, and what waited in it closes (see the module's docstring; the
    questions for the lecturer are closed by routes/resets.py). Returns how
    many students and sessions were reset, and the sessions' ids."""
    eid = ex["exercise_id"]
    waiting: list[int] = []
    with db.conn() as c:
        if course_id is not None:
            rows = c.execute(
                "SELECT s.id, s.user_id FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.exercise = ? AND s.reset_at IS NULL AND COALESCE(s.course_id, '') = ? "
                "AND u.role = 'student'", (eid, course_id)).fetchall()
        else:
            users = {int(u) for u in user_ids}
            sids = list(session_ids)
            if sids:
                users |= {r["user_id"] for r in c.execute(
                    f"SELECT user_id FROM sessions WHERE exercise = ? AND id IN ({_marks(sids)})", (eid, *sids))}
            users_l = sorted(users)
            rows = c.execute(
                f"SELECT id, user_id FROM sessions WHERE exercise = ? AND reset_at IS NULL "
                f"AND user_id IN ({_marks(users_l)})", (eid, *users_l)).fetchall() if users_l else []
        ids = [r["id"] for r in rows]
        if ids:
            m = _marks(ids)
            c.execute(f"UPDATE sessions SET reset_at = CURRENT_TIMESTAMP, reset_by = ? "
                      f"WHERE id IN ({m}) AND reset_at IS NULL", (by, *ids))
            # A sign-off request waiting for the lecturer: its request is woken below.
            waiting = [r["id"] for r in c.execute(
                f"SELECT id FROM step_checks WHERE status = 'pending' AND session_id IN ({m})", ids)]
            c.execute(f"UPDATE step_checks SET status = 'reset', delivered = 1, decided_at = CURRENT_TIMESTAMP "
                      f"WHERE session_id IN ({m}) AND status IN ('pending', 'waiting')", ids)
            c.execute(f"UPDATE probes SET status = 'cancelled' WHERE status = 'pending' AND session_id IN ({m})", ids)
            c.execute(f"UPDATE probes SET review_status = 'reset' WHERE review_status = 'waiting' "
                      f"AND session_id IN ({m})", ids)
    steps._wake(waiting)
    if course_id is not None and pacing.is_paced(ex):
        # The whole class starts over: the steps open as at the start of the lab.
        pacing.set_released(ex, course_id, pacing.open_from_start(ex))
    return {"students": len({r["user_id"] for r in rows}), "sessions": len(ids), "session_ids": ids}

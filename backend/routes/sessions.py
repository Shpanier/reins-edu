import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import courses, db, deps, environment, pacing, variants

router = APIRouter()


class StartSessionRequest(BaseModel):
    # The student's choice after login (plugin 0.4.0+). Either may be left out
    # when there is only one possibility; see courses.resolve().
    course_id: Optional[str] = None
    exercise_id: Optional[str] = None
    # Plugin 0.4.3+: the student's OS, for the tutor (backend/environment.py).
    client_os: Optional[str] = None


def _trace_key(c, session_id: str) -> str:
    """The key the plugin signs this session's local trace with, so a student's
    exported trace can be checked for edits (see backend/trace.py). Made on
    first use, so sessions from before this column existed get one too."""
    row = c.execute("SELECT trace_key FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if row and row["trace_key"]:
        return row["trace_key"]
    key = secrets.token_hex(32)
    c.execute("UPDATE sessions SET trace_key = ? WHERE id = ?", (key, session_id))
    return key


def resume_minutes(exercise: dict) -> int:
    """How recent a session must be to be resumed; 0 = always."""
    value = exercise.get("resume_minutes")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0 if pacing.is_paced(exercise) else 30


@router.get("/my-exercises")
def my_exercises(user: dict = Depends(deps.current_user)):
    """The courses and exercises this user may open now, when they last worked
    on each, and the one to open without asking (backend/courses.py choices()).
    The student chat reads it on every page load, so its exercise menu shows
    what the teacher offers now, not what was offered at login."""
    return courses.choices(user)


@router.post("/sessions")
def start_session(req: StartSessionRequest, user: dict = Depends(deps.current_user)):
    user_id = user["id"]
    try:
        course_id, exercise = courses.resolve(user, req.course_id, req.exercise_id)
    except courses.CourseError as e:
        raise HTTPException(e.status, str(e))

    with db.conn() as c:
        # Resume this (user, exercise)'s latest session, with its progress and
        # its transcript (backend/transcript.py), when it was active within the
        # exercise's resume_minutes (0 = however old). Default: always for a
        # class-paced lab, which outlasts a break; otherwise 30 minutes, the
        # dashboard's "active" window, so a refresh doesn't spawn duplicate rows.
        # A session the lecturer reset is never resumed (backend/resets.py): the
        # student starts the exercise from scratch.
        minutes = resume_minutes(exercise)
        recent = f"AND last_active_at >= datetime('now', '-{minutes} minutes')" if minutes else ""
        existing = c.execute(
            f"""
            SELECT id, mode, variant FROM sessions
            WHERE user_id = ? AND exercise = ? AND reset_at IS NULL
              {recent}
            ORDER BY last_active_at DESC LIMIT 1
            """,
            (user_id, exercise["exercise_id"]),
        ).fetchone()

        if existing:
            c.execute(
                "UPDATE sessions SET last_active_at = CURRENT_TIMESTAMP, "
                "course_id = COALESCE(?, course_id), client_os = COALESCE(?, client_os) WHERE id = ?",
                (course_id, environment.clean_os(req.client_os), existing["id"]),
            )
            return {
                "session_id": existing["id"],
                "course_id": course_id,
                "exercise_id": exercise["exercise_id"],
                "variant": existing["variant"],
                "mode": existing["mode"],
                "trace_key": _trace_key(c, existing["id"]),
            }

        session_id = str(uuid.uuid4())
        variant_id = variants.assign(exercise["exercise_id"])
        trace_key = secrets.token_hex(32)
        c.execute(
            "INSERT INTO sessions (id, user_id, exercise, mode, variant, trace_key, course_id, client_os) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, user_id, exercise["exercise_id"], exercise["default_mode"], variant_id, trace_key,
             course_id, environment.clean_os(req.client_os)),
        )

    return {
        "session_id": session_id,
        "course_id": course_id,
        "exercise_id": exercise["exercise_id"],
        "variant": variant_id,
        "mode": exercise["default_mode"],
        "trace_key": trace_key,
    }

"""The student's own copy of a session, to download (backend/my_work.py):
one HTML page with the lab, how far they got, and the whole conversation.
Students get their own sessions, except in an exam (backend/exam.py);
teachers any session."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from backend import deps, exam, exercises, my_work

router = APIRouter()


def _exercise(exercise_id: str):
    try:
        return exercises.get(exercise_id)
    except KeyError:  # removed since: no exam to keep closed
        return None


@router.get("/my-work/{session_id}", response_class=HTMLResponse)
def download_my_work(session_id: str, lang: Optional[Literal["he", "en"]] = None,
                     user: dict = Depends(deps.current_user)):
    """lang: the page's own words in Hebrew or English (default: the lab's language)."""
    s = deps.require_owns_session(session_id, user)
    if not deps.is_teacher(user) and exam.enabled(_exercise(s["exercise"])):
        raise HTTPException(403, "This exercise is an exam: its work can't be downloaded")
    page, name = my_work.page(session_id, lang)
    return HTMLResponse(page, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                       "Cache-Control": "no-store"})

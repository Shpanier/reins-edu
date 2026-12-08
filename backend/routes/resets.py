"""The lecturer's reset of students' work in an exercise (backend/resets.py):
one student, some students, or the whole class start the exercise from
scratch; their earlier work stays on the server, for the lecturer only."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import deps, exercises, resets
from backend.routes import review

router = APIRouter()


def _exercise(exercise_id: str) -> dict:
    try:
        return exercises.get(exercise_id)
    except KeyError:
        raise HTTPException(404, "Unknown exercise")


@router.get("/exercises/{exercise_id}/resets")
def reset_overview(exercise_id: str, teacher: dict = Depends(deps.require_teacher)):
    """Who has work in the exercise now (by course), and the work reset earlier."""
    return resets.overview(_exercise(exercise_id))


class StudentsReset(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=5000)
    # Or the students of these sessions (a student's card on the class page).
    session_ids: list[str] = Field(default_factory=list, max_length=5000)


@router.post("/exercises/{exercise_id}/resets/students")
def reset_students(exercise_id: str, req: StudentsReset, teacher: dict = Depends(deps.require_teacher)):
    """These students start the exercise from scratch."""
    ex = _exercise(exercise_id)
    if not req.user_ids and not req.session_ids:
        raise HTTPException(400, "Name the students to reset.")
    out = resets.reset(ex, user_ids=req.user_ids, session_ids=req.session_ids, by=teacher["id"])
    review.close_for_reset(out["session_ids"])
    return out


class ClassReset(BaseModel):
    course_id: Optional[str] = None  # None / "": the students outside every course


@router.post("/exercises/{exercise_id}/resets/class")
def reset_class(exercise_id: str, req: ClassReset, teacher: dict = Depends(deps.require_teacher)):
    """Every student of the course with work in the exercise starts it from scratch."""
    ex = _exercise(exercise_id)
    out = resets.reset(ex, course_id=req.course_id or "", by=teacher["id"])
    review.close_for_reset(out["session_ids"])
    return out

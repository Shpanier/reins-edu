"""The lecturer sends students the exact answer (backend/sent_answers.py):
what can be sent for each step, sending it, and what a session was sent."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import deps, exercises, sent_answers

router = APIRouter()


def _exercise(exercise_id: str) -> dict:
    try:
        return exercises.get(exercise_id)
    except KeyError:
        raise HTTPException(404, "Unknown exercise")


@router.get("/exercises/{exercise_id}/answers")
def answer_options(exercise_id: str, teacher: dict = Depends(deps.require_teacher)):
    """For each step: its questions with their model answers, its correct result, its solution."""
    return {"steps": sent_answers.options(_exercise(exercise_id))}


class SendAnswer(BaseModel):
    step: Optional[int] = None
    kind: str
    text: str = Field(min_length=1, max_length=60_000)
    question: str = ""
    # Who: these sessions and/or these students' latest sessions, or the whole class of a course.
    session_ids: list[str] = Field(default_factory=list, max_length=5000)
    user_ids: list[int] = Field(default_factory=list, max_length=5000)
    whole_class: bool = False
    course_id: Optional[str] = None   # with whole_class; None or '': the students outside every course


@router.post("/exercises/{exercise_id}/answers/send")
def send_answer(exercise_id: str, req: SendAnswer, teacher: dict = Depends(deps.require_teacher)):
    _exercise(exercise_id)
    who = sent_answers.recipients(exercise_id, req.session_ids, req.user_ids, req.course_id, req.whole_class)
    if not who:
        raise HTTPException(400, "No student to send it to.")
    try:
        return sent_answers.send(exercise_id, req.step, req.kind, req.text, who, by=teacher.get("id"),
                                 question=req.question)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@router.get("/sessions/{session_id}/sent-answers")
def session_sent_answers(session_id: str, teacher: dict = Depends(deps.require_teacher)):
    """What this session was sent, newest first."""
    return sent_answers.sent_for([session_id]).get(session_id, [])

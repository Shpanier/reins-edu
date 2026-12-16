import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import db, deps, exam, exercises, open_questions, pacing, switches
from backend.agents import grader, probe

router = APIRouter()
log = logging.getLogger(__name__)


class ProbeSuggestRequest(BaseModel):
    session_id: str
    lang: Literal["en", "he"] = "en"


class ProbeSendRequest(BaseModel):
    session_id: str
    bodies: list[str]
    source: str = "suggested"  # suggested | edited | manual


class ProbeAnswerRequest(BaseModel):
    probe_id: int
    answer: str
    # Leave the first answer as it is, without adding what was missing (fair_grading).
    keep_first: bool = False


class ProbeClassifyRequest(BaseModel):
    session_id: str
    text: str


class ProbeOverrideRequest(BaseModel):
    probe_id: int
    grade: int


def _exercise(s: dict):
    try:
        return exercises.get(s["exercise"])
    except KeyError:
        return None


@router.get("/probes/pending/{session_id}")
def pending(session_id: str, user: dict = Depends(deps.current_user)):
    """The questions waiting for the student's answer, oldest first. source
    'quiz': a class-paced lab's question after a step (quiz_step, shown by its
    label, e.g. "B6")."""
    s = deps.require_owns_session(session_id, user)
    return open_questions.pending(session_id, _exercise(s))


@router.post("/probes/classify")
def classify(req: ProbeClassifyRequest, user: dict = Depends(deps.current_user)):
    """A message the student wrote while a question is open: its answer, a
    question of their own, or unsure (the chat then asks them). exercise.yaml
    answer_in_chat; see backend/open_questions.py."""
    s = deps.require_owns_session(req.session_id, user)
    return open_questions.classify(s, _exercise(s), req.text)


@router.post("/probes/answer")
async def answer(req: ProbeAnswerRequest, user: dict = Depends(deps.current_user)):
    with db.conn() as c:
        p = c.execute("SELECT session_id, body, quiz_key, status, first_answer, first_grade, first_why "
                      "FROM probes WHERE id = ?", (req.probe_id,)).fetchone()
        if not p:
            raise HTTPException(404, "Unknown probe")
        s = c.execute(
            "SELECT exercise, variant FROM sessions WHERE id = ?", (p["session_id"],)
        ).fetchone()
    # A student may only answer probes on their own session.
    deps.require_owns_session(p["session_id"], user)
    # Answered meanwhile (another tab), or withdrawn when the teacher reset the student.
    if p["status"] != "pending":
        raise HTTPException(409, f"This question is {p['status']}")
    variant = exercises.variant(s["exercise"], s["variant"])
    ex = exercises.get(s["exercise"])
    # A quiz question is graded against the teacher's model answer.
    reference = pacing.quiz_reference(ex, p["quiz_key"]) if p["quiz_key"] else None
    # Auto-grading is best-effort: a transient LLM outage must never lose the
    # student's answer or 500 the request. On failure, save with no grade so the
    # teacher can grade it manually (via /probe/override) later.
    fair = switches.on("fair_grading", ex)
    is_exam = exam.enabled(ex)
    first = p["first_answer"]
    # The second half of an answer joins the first: the lecturer reads, and the grader grades, both.
    text = f"{first}\n\n➕ {req.answer}" if first and not req.keep_first else (first or req.answer)
    missing = ""
    if first and req.keep_first:
        score, why = p["first_grade"], p["first_why"]
    else:
        if not req.answer.strip():
            raise HTTPException(422, "The answer is empty")
        try:
            if fair:
                score, why, missing = await grader.grade_fair(
                    p["body"], text, variant["params"], reference,
                    pacing.quiz_rubric(ex, p["quiz_key"]) if p["quiz_key"] else None)
            else:
                score, why = await grader.grade(p["body"], text, variant["params"], reference)
        except Exception:
            log.exception("auto-grading failed for probe %s; saving ungraded", req.probe_id)
            score, why = None, "Auto-grading is temporarily unavailable — your answer was saved."
        if first and (p["first_grade"] or 0) > (score if score is not None else -1):
            score, why = p["first_grade"], p["first_why"]  # adding to an answer never lowers its grade
    # Partly right (fair_grading): the student may add what is missing, once, before the
    # grade is set. Never in an exam: it would tell them the answer wasn't right.
    if fair and not is_exam and not first and score == 1 and missing:
        with db.conn() as c:
            cur = c.execute("UPDATE probes SET first_answer = ?, first_grade = ?, first_why = ? "
                            "WHERE id = ? AND status = 'pending' AND first_answer IS NULL",
                            (req.answer, score, why, req.probe_id))
        if cur.rowcount == 0:
            raise HTTPException(409, "This question was answered or withdrawn meanwhile")
        return {"auto_grade": None, "why": None, "review": False, "missing": missing}
    # A quiz answer graded too low waits for the teacher, who lets the student
    # continue or asks them to answer again (exercise.yaml quiz_review).
    review = bool(p["quiz_key"]) and pacing.needs_review(ex, score)
    with db.conn() as c:
        cur = c.execute(
            "UPDATE probes SET answer = ?, auto_grade = ?, auto_why = ?, review_status = ?, "
            "status = 'answered', answered_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'",
            (text, score, why if score is not None else None, "waiting" if review else None,
             req.probe_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(409, "This question was answered or withdrawn meanwhile")
    if is_exam:
        # An exam (backend/exam.py): the grade and the grader's reason are kept for
        # the teacher only; the student is told the answer was recorded.
        return {"auto_grade": None, "why": None, "review": False, "exam": True}
    # review: the next step waits for the teacher's decision about this answer.
    # The grader's reason then goes to the teacher only (auto_why): it tends to
    # say what the right answer is, and the student may be asked to answer again.
    return {"auto_grade": score, "why": None if review else why, "review": review}


@router.post("/probe/suggest")
async def suggest(req: ProbeSuggestRequest, teacher: dict = Depends(deps.require_teacher)):
    with db.conn() as c:
        s = c.execute(
            "SELECT exercise, variant FROM sessions WHERE id = ?", (req.session_id,)
        ).fetchone()
        if not s:
            raise HTTPException(404, "Unknown session")

    variant = exercises.variant(s["exercise"], s["variant"])
    # The probe agent threads in the full session transcript as memory and is
    # told not to repeat already-sent probes, so suggestions stay grounded and
    # fresh. Language is the teacher's per-request choice.
    suggestions = await probe.suggest_probes(
        req.session_id, s["variant"], variant["params"], req.lang
    )
    return [item.model_dump() for item in suggestions]


@router.post("/probe/send")
def send(req: ProbeSendRequest, teacher: dict = Depends(deps.require_teacher)):
    with db.conn() as c:
        if not c.execute("SELECT 1 FROM sessions WHERE id = ?", (req.session_id,)).fetchone():
            raise HTTPException(404, "Unknown session")
        inserted = []
        for body in req.bodies:
            cur = c.execute(
                "INSERT INTO probes (session_id, body, source) VALUES (?, ?, ?)",
                (req.session_id, body, req.source),
            )
            inserted.append(cur.lastrowid)
    return {"probe_ids": inserted}


@router.post("/probe/override")
def override(req: ProbeOverrideRequest, teacher: dict = Depends(deps.require_teacher)):
    # Grades are 0-2; reject anything else instead of silently storing it.
    if req.grade < 0 or req.grade > 2:
        raise HTTPException(422, "grade must be between 0 and 2")
    with db.conn() as c:
        result = c.execute(
            "UPDATE probes SET override_grade = ? WHERE id = ?",
            (req.grade, req.probe_id),
        )
        if result.rowcount == 0:
            raise HTTPException(404, "Unknown probe")
    return {"ok": True}

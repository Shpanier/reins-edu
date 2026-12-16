"""The tutor's full system prompt for one session: the exercise and variant
(backend/prompts.py), the step the student is on (backend/steps.py) and the
student's environment. Shared by /api/ask and the teacher's "regenerate"
buttons, so a regenerated answer sees exactly what the first one saw."""
from typing import Any

from backend import environment, exam, exercises, open_questions, pacing, steps, switches
from backend.agents import memory
from backend.prompts import student_system_prompt


def system_prompt_for(session: dict[str, Any], plain: bool = False) -> str:
    """[session]: a sessions row with id, exercise, variant, mode. [plain]: the
    student's client shows plain text only (older IDE plugins)."""
    ex = exercises.get(session["exercise"])
    variant = exercises.variant(session["exercise"], session["variant"])
    prompt = student_system_prompt(ex, variant, session["mode"])
    env = environment.tutor_block(session["id"], ex)
    if env:
        prompt += "\n\n" + env
    if pacing.is_paced(ex):
        prompt += "\n\n" + pacing.tutor_context(ex, session["id"], session.get("course_id"))
    elif steps.steps_of(ex):
        prompt += "\n\n" + steps.tutor_context(ex, session["id"], plain)
    # An exam: answers are graded later by the lecturer, never in the chat (backend/exam.py).
    exam_block = exam.tutor_block(ex)
    if exam_block:
        prompt += "\n\n" + exam_block
    # A quiz or teacher's question the student hasn't answered: don't answer it for them.
    open_q = open_questions.tutor_block(session["id"])
    if open_q:
        prompt += "\n\n" + open_q
    # What the lecturer's switches ask of the tutor (backend/switches.py).
    if switches.on("notice_tries", ex):
        tried = memory.tries_block(session["id"], ex)
        if tried:
            prompt += "\n\n" + tried
    rules = switches.tutor_rules(ex)
    if rules:
        prompt += "\n\n" + rules
    return prompt

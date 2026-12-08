"""An exercise given as an exam: exercise.yaml `exam: true`, or the "This
exercise is an exam" switch in the dashboard's exercise editor. Off by default.

In an exam the student is never told whether an answer is right:
- An answer to a question (a quiz question after a step, or one the lecturer
  sent) is graded and kept for the lecturer as usual, but the student is told
  only that it was recorded and will be graded later as part of the exam grade
  (routes/probes.py, student_app/app.py). No grade and no grader's reason.
- No answer waits for the lecturer (exercise.yaml quiz_review counts as 'off'):
  being held, or asked to answer again, would tell the student the answer was
  wrong (backend/pacing.py).
- An output pasted for a step is checked and kept with the result, for the
  lecturer (flagged in the class view when it didn't match), but the student
  is told only that it was recorded, and goes on either way (pacing.finish).
  A chat message is never taken as the step's output by itself: the chat asks
  the student every time (pacing.detect_output), since finishing only on a
  match would give the result away.
- The tutor is told the same, so it neither grades the student's answers nor
  says whether they are right (backend/prompting.py).
- The student can't download their work (backend/my_work.py, "My work" in the
  chat): the lecturer still can, from any session.

Everything else works as in any lab: the steps, and the lecturer's view of
every answer, grade and output in the dashboard.
"""
from typing import Any, Optional


def enabled(ex: Optional[dict[str, Any]]) -> bool:
    """Is this exercise an exam? (exercise.yaml exam, default false)"""
    return (ex or {}).get("exam") is True


TUTOR_BLOCK = (
    "EXAM: this exercise is an exam. The student's answers to the questions the chat asks "
    "them are recorded and graded later by the lecturer, as part of the exam grade. Never "
    "tell the student whether an answer of theirs is right, wrong or partly right, never "
    "grade or score it, and never say what the right answer is. If they ask, say that "
    "their answers are graded later by the lecturer.")


def tutor_block(ex: Optional[dict[str, Any]]) -> Optional[str]:
    """The system-prompt block for an exam, or None."""
    return TUTOR_BLOCK if enabled(ex) else None

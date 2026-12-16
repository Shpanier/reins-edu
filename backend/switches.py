"""Switches for what students get, each turned on or off by the lecturer.

Nine changes that came from a student survey (December 2026). Each has its own
switch (dashboard: Settings), so a class can be taught with or without it and
the two compared. All are off until the lecturer turns them on; a change
applies at once, to every exercise, with no restart.

  fair_grading     quiz answers are graded against what the question asks and the
                   question's rubric, not against every detail of the model answer;
                   a partly right answer can be completed once (agents/grader.py,
                   routes/probes.py)
  short_answers    the tutor answers in about SHORT_WORDS words, with an "Explain
                   more" button (agents/tutor.py, student_app/app.py)
  explain_simply   a button that explains a concept in plain words at once. What was
                   asked is not kept: the lecturer sees only how often it was used
                   (routes/explain.py)
  sheet_panel      the opening message (a formula sheet) opens beside the chat
                   (routes/explain.py, public/reins-chat.js)
  notice_tries     the tutor is told what the student already tried on the step, and a
                   rejected output says what the check looked for (agents/memory.py)
  question_button  a "My question" button, and a few seconds to take an answer back
                   before it is sent (student_app/app.py)
  quick_answers    with review mode on, questions about a tool, syntax or a concept
                   are answered at once; the rest wait for the lecturer
                   (agents/triage.py, routes/ask.py)
  resume_card      back after a break: where the student stopped, and how to bring
                   their environment back (student_app/app.py)
  mixed_text       English inside a Hebrew line keeps its place (student_app/bidi.py)

In an exam (backend/exam.py) explain_simply and quick_answers are off whatever
their switch says: there, nothing reaches a student without the lecturer.

Every change is logged with its time (table switch_log), so what a class had
on a given day can be told later.
"""
from typing import Any, Optional

from backend import db, exam

SWITCHES = ("fair_grading", "short_answers", "explain_simply", "sheet_panel", "notice_tries",
            "question_button", "quick_answers", "resume_card", "mixed_text")
# Never on in an exam: they answer a student without the lecturer.
NOT_IN_EXAMS = ("explain_simply", "quick_answers")

# short_answers: about this many words in each language.
SHORT_WORDS = 70


def _key(name: str) -> str:
    if name not in SWITCHES:
        raise KeyError(name)
    return f"switch_{name}"


def on(name: str, ex: Optional[dict[str, Any]] = None) -> bool:
    """Is this switch on (for this exercise, when given)?"""
    key = _key(name)
    if name in NOT_IN_EXAMS and exam.enabled(ex):
        return False
    with db.conn() as c:
        row = c.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
    return bool(row) and row["value"] == "on"


def for_exercise(ex: Optional[dict[str, Any]] = None) -> dict[str, bool]:
    """Every switch as it is for this exercise, for the student chat."""
    with db.conn() as c:
        stored = {r["key"] for r in c.execute(
            "SELECT key FROM system_settings WHERE key LIKE 'switch\\_%' ESCAPE '\\' AND value = 'on'")}
    is_exam = exam.enabled(ex)
    return {name: _key(name) in stored and not (is_exam and name in NOT_IN_EXAMS) for name in SWITCHES}


def set_many(changes: dict[str, bool], by: Optional[int] = None) -> None:
    """Turn switches on or off. Only a real change is logged. KeyError for an unknown one."""
    for name in changes:
        _key(name)
    now = for_exercise()
    with db.conn() as c:
        for name, value in changes.items():
            if now[name] == bool(value):
                continue
            c.execute("INSERT INTO system_settings(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (_key(name), "on" if value else "off"))
            c.execute("INSERT INTO switch_log (name, is_on, changed_by) VALUES (?, ?, ?)", (name, int(bool(value)), by))


def overview() -> list[dict[str, Any]]:
    """The switches for the dashboard, in order: {id, on, since, in_exams}."""
    state = for_exercise()
    with db.conn() as c:
        since = {r["name"]: r["at"] for r in c.execute("SELECT name, MAX(at) AS at FROM switch_log GROUP BY name")}
    return [{"id": name, "on": state[name], "since": since.get(name), "in_exams": name not in NOT_IN_EXAMS}
            for name in SWITCHES]


# --- what the tutor is told -----------------------------------------------------------------

SHORT_RULE = (
    f"LENGTH: at most about {SHORT_WORDS} words in each language, in short sentences and everyday words, "
    "with one idea or one next step. A code block of up to 4 lines doesn't count. No introduction, no "
    "summary, no list of everything that might be wrong. Only when the student asks you to explain more "
    "may you use up to 200 words.")

TRIES_RULE = (
    "WHAT THEY ALREADY TRIED: read the conversation and the pasted outputs before you answer. Never "
    "repeat a hint or a fix that was already given on this step. If they tried it and the result stayed "
    "the same, say what that rules out and give the next thing to check. If they ask about one part, "
    "answer that part and not another; if you can't tell which part they mean, ask them one short "
    "question instead of guessing. Don't solve a problem they didn't ask about. Be specific: name the "
    "line, the file or the command to look at, never only \"check your configuration\".")

MIXED_RULE = (
    "MIXED TEXT: in a Hebrew sentence, put every command, file name, option and code word in backticks.")


def tutor_rules(ex: Optional[dict[str, Any]] = None) -> str:
    """The rules of the switches that are on, for the tutor's system prompt; empty when none is."""
    state = for_exercise(ex)
    rules = []
    if state["notice_tries"]:
        rules.append(TRIES_RULE)
    if state["mixed_text"]:
        rules.append(MIXED_RULE)
    if state["short_answers"]:
        rules.append(SHORT_RULE)
    return "\n\n".join(rules)

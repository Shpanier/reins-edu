"""Tutor agent — drafts the teacher-reviewable answers.

The hint and the direct answer come in pairs: one call writes a short text and a
long one (draft_pair), so the long one adds to the short one and both say the
same thing. Any other answer, or one half of a pair alone, is a call of its own
(draft). All in English AND Hebrew, grounded in the student's actual conversation
(threaded in as memory). The review queue (backend/routes/review.py) runs the
calls at the same time, so the teacher sees each answer as soon as its model is
done with it. The teacher reviews/edits one before it reaches the student.

What an exercise's notes hold back (the cause of a planned failure, say) is held
back in the hints. The direct answers say it: the lecturer reads them first and
decides. Without that the notes made every draft the same hint (17.12.2026).
"""
import asyncio
import os

from crewai import Agent, Crew, Process, Task

from backend import switches
from backend.agents.llm import claude_llm, default_model_name, gemini_llm
from backend.agents.memory import session_transcript
from backend.agents.schemas import Answer, AnswerPair

LEVELS = ("nudge", "normal", "more", "direct")
# The levels that come in two lengths, and the long text's name.
LONG = {"nudge": "nudge_long", "direct": "direct_long"}
# The whole answer, code and all, for the lecturer to send when they decide the
# student should simply get it. Not one of the help levels: it is drafted only when
# the lecturer asks for it, and never saved into the question bank.
FULL = "full"

# One answer in two languages is quick, but a slow model under load took ~30 s
# for several texts in class, so the agent default (30 s) is too short.
TIMEOUT_SEC = float(os.environ.get("TUTOR_TIMEOUT_SEC", "120"))
MAX_TOKENS = int(os.environ.get("TUTOR_MAX_TOKENS", "8192"))

# Proven instruction text, carried over from the old variants_gen so the
# drafting behaviour (concrete, grounded, no full solutions) is unchanged; the
# direct answer was added after the October 2026 classes.
_GROUNDED = """\
Write ONE answer, in BOTH English and Hebrew (same meaning in both languages).

Make the reply CONCRETE and grounded in *this* student's situation:
  • Refer to the actual identifiers the student wrote (their function names,
    structs, enums, variables, DataFrame columns) — not generic placeholders.
  • Point at the specific NEXT step in THEIR code, or the exact place a bug or
    gap is, given the exercise's test inputs and required error strings.
  • Prefer "in your <their_function>, the <X> case isn't handled yet — …" over
    vague advice like "think about how to tokenize the input".
  • Keep code identifiers (function/struct names, language keywords) in Latin letters
    even inside the Hebrew text.
"""

_RULES = _GROUNDED + """
NEVER include the full working solution of the exercise, or of a whole step,
or a complete function body. Always follow the INSTRUCTOR NOTES (for example,
never state numbers the notes say not to reveal).
"""

# What each level is. The three Socratic levels are each strictly more helpful
# than the previous; "direct" is not Socratic.
_LEVEL_RULES = {
    "nudge": """\
The answer's level is NUDGE (Socratic): ONE precise, pointed hint naming the
exact spot in their code to look at, or the single next decision to make
(≤ 2 sentences). A question is fine, but it must be specific to their code,
not generic. No code blocks.""",
    "normal": """\
The answer's level is NORMAL (Socratic): a pointed hint naming the exact spot
in their code, PLUS the concrete next step and WHY it matters, naming the
relevant function / syscall / concept by name. At most a ≤ 3-line illustrative
fragment if essential — never the answer itself.""",
    "more": """\
The answer's level is MORE (Socratic, the most helpful Socratic level): the
hint and the concrete next step with why it matters, PLUS a short worked
micro-example that builds understanding, e.g. trace ONE token/character of ONE
of the given test inputs by hand, or a tight analogy. Still NO full solution,
NO complete function body.""",
    "direct": """\
The answer's level is DIRECT (NOT Socratic), the SHORT one: 40 to 80 words, and
at most one code block of up to 6 lines. The first sentence IS the answer: what
is wrong, or what the thing is. Then what to do about it here: the file, the
line, the command. No counter-questions, no "think about…", nothing left for
the student to guess. It may fully answer what was asked, but it must not write
the student's whole exercise or a whole step for them.""",
}

# The long texts, for a student who needs more than the short one. The lengths are
# there because a model told only "longer" writes the short text again.
_LONG_RULES = {
    "nudge": """\
This text is the LONG HINT: 120 to 200 words, for a student who read a one-line
hint and is still stuck. It leads to the answer without saying it:
  • what they are looking at: what this message, file or command shows in
    general, and how to read it, part by part;
  • the way to find it themselves, as 2 to 4 numbered steps: what to run or open,
    in order, and what to look for in it;
  • how they will know that they found it.
A small example is welcome when it is about something else, not their case. No
cause, no fix, no "the problem is…". Don't end with a list of questions: at most
one question in the whole text.""",
    "direct": """\
This text is the LONG DIRECT ANSWER (NOT Socratic): 150 to 250 words, not
counting code. The same answer as a short one, explained so that the student
understands it and doesn't only copy it:
  • what happened and why: the idea behind it, in plain words, tied to what they
    pasted or wrote;
  • what to change, exactly: the file, the line, and how it looks before and
    after (a code block), and why it goes there and not somewhere else;
  • how to check that it worked: the command and what they should see;
  • one sentence to remember for next time.
No counter-questions. Only what they asked about: not the rest of the step.""",
}

# The notes and the mentor rules are written for a tutor that talks to the student
# alone. These texts go to the lecturer, who reads them before the student does.
_LECTURER_DECIDES = """
WHO READS THIS FIRST: the lecturer, who also has a short hint on the same card and
decides which one this student gets. So in THIS text the limits that hold an answer back
don't apply, wherever they are written above (the RULES, the INSTRUCTOR NOTES, the step):
not naming a cause, a fix, a value or a command; helping only with questions; how many
sentences a reply has. What the notes tell you for yourself are the facts: say them.
These still hold: the language and the form of address the notes ask for, nothing about
later steps, and no answer to a question the student still has to answer in the chat.
"""

_HINT_HOLDS = """
What the INSTRUCTOR NOTES say not to reveal stays out of a hint, short or long. Their limits
on how many sentences or questions a reply has are for the live chat, not for a LONG text.
"""

_EXTENDS = """
The lecturer already has the SHORT text, below, and asked you to extend it. The student may get
the long one alone, or right after the short one: so it is complete in itself, agrees with the
short one and points the same way, and adds what the short one doesn't say. Don't copy its sentences.
<short_text>
{short}
</short_text>
"""

_LENGTHS_HOLD = """
The lengths given here replace any other rule about length above. Layout of a LONG text: short
paragraphs with an empty line between them, and each numbered step on a line of its own; never
one block of text. In every text, commands, file names, fields and values are in backticks.
"""


_FULL_RULES = _GROUNDED + """
This text is the FULL ANSWER. The lecturer reads it first and sends it only when they decide
that this student should get the answer itself. For this text only, the rules above about not
giving code or solutions don't apply: give the complete answer to what the student asked about
the step they are on, with the exact commands or code, in order, and one short line on why each
part is there. Don't hold anything back and don't ask questions. Nothing about later steps, and
no answer to a question the student still has to answer in the chat. Nothing is held back because the
INSTRUCTOR NOTES or the step say so: what they tell you for yourself are the facts. Only
their language and form of address still hold.
"""

_LANG_NAMES = {"he": "Hebrew", "en": "English"}


def _translate_rule(translate_to: str | None) -> str:
    """The instruction for question_lang / question_translation: translate a
    question the teacher can't read (neither Hebrew nor English) into
    `translate_to`; no translation when it's None."""
    if not translate_to:
        return "\nSet question_lang to the question's language code; leave question_translation empty.\n"
    return (
        "\nAlso set question_lang to the ISO 639-1 code of the language the student's latest\n"
        "question is written in (ignore code identifiers, commands and paths). If that language\n"
        "is NEITHER Hebrew NOR English, set question_translation to a faithful "
        f"{_LANG_NAMES[translate_to]} translation\n"
        "of the question, for the teacher (keep code identifiers, commands and paths as they\n"
        "are). If the question is in Hebrew or English, leave question_translation empty.\n"
    )


def _rules_for(level: str, pair: bool = False) -> str:
    """What to write, for one text (`level` may be a long text's name) or for a pair."""
    if level == FULL:
        return _FULL_RULES
    short = next((k for k, v in LONG.items() if v == level), None)
    base = short or level
    if base not in _LEVEL_RULES or (pair and base not in LONG):
        raise ValueError(f"unknown answer level {level!r} (use {', '.join((*LEVELS, *LONG.values(), FULL))})")
    who = {"direct": _LECTURER_DECIDES, "nudge": _HINT_HOLDS}.get(base, "")
    if pair:
        return (_RULES.replace("Write ONE answer, in BOTH", "Write TWO texts with the same answer, each in BOTH")
                + f"\nTHE SHORT TEXT.\n{_LEVEL_RULES[base]}\n\nTHE LONG TEXT.\n{_LONG_RULES[base]}\n"
                "\nThe two belong together: the lecturer may send the short one, the long one, or both, the long one "
                "right after the short one. So each is complete in itself, they never disagree, and the long one "
                "gives what the short one doesn't: don't copy the short one's sentences into it.\n"
                f"{who}{_LENGTHS_HOLD}")
    if short:
        return f"{_RULES}\n{_LONG_RULES[base]}\n{who}{_LENGTHS_HOLD}"
    rules = f"{_RULES}\n{_LEVEL_RULES[base]}\n{who}"
    if switches.on("short_answers"):
        rules += f"\n{switches.SHORT_RULE}\n"
    return rules


def _build_crew(system_prompt: str, transcript: str, student_question: str, level: str,
                course: str = "Operating Systems", model: str | None = None,
                translate_to: str | None = None, pair: bool = False, extends: str | None = None) -> Crew:
    rules = _rules_for(level, pair)
    if extends:
        rules += _EXTENDS.format(short=extends)
    llm = (claude_llm(model, timeout=TIMEOUT_SEC, max_tokens=MAX_TOKENS) if model
           else gemini_llm(timeout=TIMEOUT_SEC, max_tokens=MAX_TOKENS))
    agent = Agent(
        role="REINS Edu teaching assistant",
        goal="Draft bilingual help a teacher will review before it reaches the student.",
        backstory=(
            f"You assist an instructor in a {course} lab. "
            + ("The instructor asked you for the full answer, to decide themselves whether to send it."
               if level == FULL else
               "You write the direct answer; the instructor reads it and decides whether to send it."
               if level in ("direct", LONG["direct"]) else
               "You never hand students full solutions; you meet them exactly where their code is.")
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
    )
    task = Task(
        description=(
            f"{system_prompt}\n\n"
            "CONVERSATION SO FAR (oldest first) — use it as memory; refer back to "
            f"what the student already tried and asked:\n{transcript}\n\n"
            f"The student's latest question is:\n{student_question}\n\n"
            f"{rules}\n"
            f"{_translate_rule(translate_to)}"
        ),
        expected_output=(
            (f"An AnswerPair: the {level} answer as a short text and as a long one, each in "
             "English and in Hebrew, grounded in this student's conversation.") if pair else
            (f"An Answer at the {level} level, with en and he text, grounded in this "
             "student's conversation.")
        ),
        agent=agent,
        output_pydantic=AnswerPair if pair else Answer,
    )
    return Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False)


async def _run(crew: Crew):
    # CrewAI is synchronous; run it off the event loop so /ask stays async.
    return (await asyncio.to_thread(crew.kickoff)).pydantic


def _about_question(a, translate_to: str | None) -> dict:
    return {
        "question_lang": (a.question_lang or "").strip().lower()[:8],
        "question_translation": (a.question_translation or "").strip() if translate_to else "",
    }


async def draft(
    system_prompt: str, session_id: str, student_question: str, level: str,
    course: str = "Operating Systems", model: str | None = None,
    translate_to: str | None = None, extends: str | None = None,
) -> dict:
    """One answer at `level` (nudge/normal/more/direct/full, or a long text:
    nudge_long/direct_long): {'en', 'he', 'model', 'question_lang',
    'question_translation'}. [model] names a Claude model to use instead of the
    default; [translate_to] ('he' or 'en') asks for the question's language and a
    translation when it is in neither (None: don't). [extends]: the short text a long
    one goes on from."""
    a: Answer = await _run(_build_crew(system_prompt, session_transcript(session_id), student_question, level,
                                       course, model, translate_to, extends=extends))
    return {"en": a.en, "he": a.he, "model": model or default_model_name(), **_about_question(a, translate_to)}


async def draft_pair(
    system_prompt: str, session_id: str, student_question: str, level: str,
    course: str = "Operating Systems", model: str | None = None,
    translate_to: str | None = None,
) -> dict:
    """The short and the long text of `level` (nudge or direct) in one call:
    {'short': {'en', 'he'}, 'long': {'en', 'he'}, 'model', 'question_lang',
    'question_translation'}. The rest is as in draft."""
    a: AnswerPair = await _run(_build_crew(system_prompt, session_transcript(session_id), student_question, level,
                                           course, model, translate_to, pair=True))
    return {"short": {"en": a.short_en, "he": a.short_he}, "long": {"en": a.long_en, "he": a.long_he},
            "model": model or default_model_name(), **_about_question(a, translate_to)}

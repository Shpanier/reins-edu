"""Which questions can be answered without the lecturer (backend/switches.py,
quick_answers).

With review mode on, every question waits for the lecturer. Most waits are short,
but "what is the flag for…" needs no lecturer. One small model call sorts a new
question: about a tool that doesn't work, about syntax, about a concept, or
anything else. Only the first three are answered at once (routes/ask.py), and the
lecturer sees them under "Answered recently". Whatever touches the step's own answer,
a decision in it, a question the chat asked, or a grade, and everything the model
isn't sure about, waits for the lecturer as before. So does everything when the
call fails or is slow.
"""
import asyncio
import logging
import re

from backend import student_llm
from backend.sanitize import sanitize

log = logging.getLogger("reins.triage")

QUICK = ("technical", "syntax", "concept")
KINDS = (*QUICK, "other")
TIMEOUT_SECONDS = 8.0

_PROMPT = """\
You sort a student's question in a hands-on lab. Reply with ONE word and nothing else:
technical   a tool, the computer or the environment doesn't work: not installed, not running,
            no permission, can't connect, can't open a file
syntax      how a command, an option or a line of code is written in general
concept     what a general term means, or the difference between two general terms
other       everything else

Reply "other" whenever the question:
- asks what to do, write, choose or decide in this step, or for its solution
- asks whether their work, output or answer is right, or why the step's result is what it is
- is about one of the OPEN QUESTIONS below, even in other words
- is personal, or about grades, time, the exam or the lecturer
- asks to explain an earlier answer more
- is unclear, or fits more than one kind
"""


def parse(reply: str) -> str:
    """The kind named in the model's reply; "other" unless it is exactly one known word."""
    words = re.findall(r"[a-z]+", (reply or "").lower())
    return words[0] if len(words) == 1 and words[0] in KINDS else "other"


async def _ask(system: str, text: str) -> str:
    out = []
    async for tok in student_llm.stream_chat(system, [{"role": "user", "content": text}], timeout=TIMEOUT_SECONDS):
        out.append(tok)
    return "".join(out)


async def kind_of(question: str, step: str = "", open_questions: list[str] | None = None) -> str:
    """technical | syntax | concept | other. Never raises."""
    system = _PROMPT
    if step:
        system += f"\nTHE STEP THEY ARE ON:\n{step}\n"
    if open_questions:
        system += "\nOPEN QUESTIONS:\n" + "\n".join(f"- {q}" for q in open_questions) + "\n"
    try:
        return parse(await asyncio.wait_for(_ask(system, sanitize(question)), TIMEOUT_SECONDS))
    except Exception as e:  # a slow or failing model: the lecturer answers, as without the switch
        log.warning("triage failed: %s (%s)", e, type(e).__name__)
        return "other"

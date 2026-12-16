"""Grader agent — scores a student's answer to a comprehension probe.

Replaces gemini_student.grade_answer for the probe flow. Returns (score, why)
so routes/probes.py keeps its existing tuple-based handling.
"""
import asyncio
import json

from crewai import Agent, Crew, Process, Task

from backend.agents.llm import gemini_llm
from backend.agents.schemas import FairGrade, Grade


def _build_crew(question: str, answer: str, variant_params: dict,
                reference: str | None = None) -> Crew:
    agent = Agent(
        role="answer grader",
        goal="Fairly score whether the student's answer shows real understanding.",
        backstory="You grade concisely and consistently on a 0-2 scale.",
        llm=gemini_llm(temperature=0.0),
        verbose=False,
        allow_delegation=False,
    )
    task = Task(
        description=(
            "Grade the student's answer to a targeted comprehension question.\n"
            "Score: 0 = wrong/missing, 1 = partially correct, 2 = correct.\n"
            f"Variant params: {json.dumps(variant_params)}\n\n"
            + (f"The teacher's model answer (judge against it; the student may word it "
               f"differently): {reference}\n" if reference else "")
            + f"Question: {question}\n"
            f"Student answer: {answer}\n\n"
            "Write `why` in the language of the question, addressed to the student."
        ),
        expected_output="A Grade with score (0|1|2) and a one-line why.",
        agent=agent,
        output_pydantic=Grade,
    )
    return Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False)


# fair_grading (backend/switches.py): in the December 2026 survey students lost half
# the grade on details the question never asked for, or on a term they had
# explained correctly in their own words. Every grade the lecturer changed went up.
_FAIR_RULES = """\
First list the parts the question EXPLICITLY asks for (`asked`). Grade only those parts.
Score: 2 = every asked part is answered correctly in substance; 1 = some asked part is
missing or wrong; 0 = nothing that was asked is answered correctly.
- The model answer is ONE good answer, usually longer than needed. A detail in it that the
  question doesn't ask for is not required: never lower the score for it, never mention it.
- A correct idea in the student's own words gets full credit without the exact term or
  command name, unless the question asks to name it.
- Spelling, grammar, style, length, and mixing Hebrew and English never lower the score.
- If the rubric below says something else about a score, the rubric wins.
- When in doubt between two scores, give the higher one.
When the score is 1, `missing` names the asked part that has no right answer yet, in the
question's own words (e.g. "why the port changed"). It must not say or hint what the answer is.
"""


def _build_fair_crew(question: str, answer: str, variant_params: dict, reference: str | None,
                     rubric: str | None) -> Crew:
    agent = Agent(
        role="fair answer grader",
        goal="Score whether the student understood what the question asked, and nothing else.",
        backstory="You are an experienced lecturer who grades what was asked, not what could be added.",
        llm=gemini_llm(temperature=0.0),
        verbose=False,
        allow_delegation=False,
    )
    task = Task(
        description=(
            "Grade the student's answer to a short comprehension question.\n"
            f"{_FAIR_RULES}\n"
            f"Variant params: {json.dumps(variant_params)}\n\n"
            + (f"The lecturer's rubric: {rubric}\n" if rubric else "")
            + (f"The lecturer's model answer: {reference}\n" if reference else "")
            + f"Question: {question}\n"
            f"Student answer: {answer}\n\n"
            "Write `why` and `missing` in the language of the question, addressed to the student."
        ),
        expected_output="A FairGrade with asked, score (0|1|2), a one-line why, and missing.",
        agent=agent,
        output_pydantic=FairGrade,
    )
    return Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False)


async def grade_fair(question: str, answer: str, variant_params: dict, reference: str | None = None,
                     rubric: str | None = None) -> tuple[int, str, str]:
    """(score, why, missing): judged by what the question asks. `missing` is empty unless the score is 1."""
    crew = _build_fair_crew(question, answer, variant_params, reference, rubric)
    result = await asyncio.to_thread(crew.kickoff)
    g: FairGrade = result.pydantic
    return int(g.score), str(g.why), str(g.missing or "").strip() if g.score == 1 else ""


async def grade(question: str, answer: str, variant_params: dict,
                reference: str | None = None) -> tuple[int, str]:
    crew = _build_crew(question, answer, variant_params, reference)
    result = await asyncio.to_thread(crew.kickoff)
    g: Grade = result.pydantic
    return int(g.score), str(g.why)

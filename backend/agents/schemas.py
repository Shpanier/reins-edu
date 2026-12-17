"""Structured-output models for the agent tasks.

Using these as CrewAI Task `output_pydantic` replaces the old brittle regex/JSON
scraping (variants_gen._parse, cloud_llm._parse_suggestions) — CrewAI validates
the model output against these shapes and retries on mismatch.
"""
from pydantic import BaseModel, Field


class Answer(BaseModel):
    """One teacher-reviewable answer at a given help level, written in both
    languages (same meaning), plus what the review queue needs about the
    question itself (backend/routes/review.py): its language and, when the
    teacher can't read it, a translation."""
    en: str = Field(description="English text")
    he: str = Field(description="Hebrew text (keep code identifiers in Latin letters)")
    question_lang: str = Field(
        default="",
        description="ISO 639-1 code of the language the student's latest question is written in "
                    "(ignore code identifiers), e.g. he, en, ar, ru",
    )
    question_translation: str = Field(
        default="",
        description="The student's latest question translated as the instructions say; "
                    "empty when the instructions ask for no translation",
    )


class AnswerPair(BaseModel):
    """Two texts with the same answer, a short one and a long one, each in both
    languages (backend/agents/tutor.py, draft_pair). The question's language and
    translation are as in Answer."""
    short_en: str = Field(description="The SHORT text in English")
    short_he: str = Field(description="The SHORT text in Hebrew (keep code identifiers in Latin letters)")
    long_en: str = Field(description="The LONG text in English: complete in itself, with more than the short one")
    long_he: str = Field(description="The LONG text in Hebrew: complete in itself, with more than the short one "
                                     "(keep code identifiers in Latin letters)")
    question_lang: str = Field(
        default="",
        description="ISO 639-1 code of the language the student's latest question is written in "
                    "(ignore code identifiers), e.g. he, en, ar, ru",
    )
    question_translation: str = Field(
        default="",
        description="The student's latest question translated as the instructions say; "
                    "empty when the instructions ask for no translation",
    )


class ProbeItem(BaseModel):
    kind: str = Field(
        description="One of: Trace, Why, Counterfactual, Failure-mode, Bug-localization"
    )
    body: str = Field(description="The question to ask the student (1-3 sentences)")
    rationale: str = Field(description="One short line: what this question tests")


class ProbeList(BaseModel):
    items: list[ProbeItem]


class Grade(BaseModel):
    score: int = Field(description="0 = wrong/missing, 1 = partial, 2 = correct", ge=0, le=2)
    why: str = Field(description="One short line explaining the score")


class FairGrade(BaseModel):
    """A grade judged by what the question asks (backend/switches.py, fair_grading)."""
    asked: list[str] = Field(description="The parts the question explicitly asks for, in its own words")
    score: int = Field(description="0 = wrong/missing, 1 = some asked part is missing or wrong, 2 = every "
                                   "asked part is right in substance", ge=0, le=2)
    why: str = Field(description="One short line explaining the score, about the asked parts only")
    missing: str = Field(
        default="",
        description="When the score is 1: which asked part has no right answer yet, named in the question's "
                    "own words, without saying what the answer is. Empty otherwise.")


class GradeRecommendation(BaseModel):
    """The LLM's judgment of how *wisely* the student used the tutor.

    Correctness is measured deterministically from the real run, so the judge
    only scores the process (goal #2, the main part) and explains it. The final
    blended grade + band are computed in Python from wise_use + correctness.
    """
    wise_use: int = Field(
        description=(
            "0-100. How well the student used the LLM to LEARN vs plug-and-play. "
            "High = specific questions about their own code/errors, gradual hints, "
            "real understanding shown in probes. Low = 'just give me the code', "
            "instant copy-paste, failed comprehension probes."
        ),
        ge=0, le=100,
    )
    rationale: str = Field(description="2-3 sentences justifying the wise_use score")
    signals: list[str] = Field(
        description="Concrete green/red flags observed, each prefixed '+ ' or '- '"
    )

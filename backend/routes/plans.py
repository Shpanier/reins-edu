"""Taking steps out of a lab or an exam on the fly (backend/plans.py): the steps'
dependencies, what taking some out would do, doing it for a class or for some
students, putting them back, and editing a step's dependencies."""
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import deps, exercises, plans, resets, steps

router = APIRouter()


def _exercise(exercise_id: str) -> dict:
    try:
        return exercises.get(exercise_id)
    except KeyError:
        raise HTTPException(404, "Unknown exercise")


@router.get("/exercises/{exercise_id}/plan")
def plan_view(exercise_id: str, teacher: dict = Depends(deps.require_teacher)):
    """The steps with their dependencies and points, the entries in force, and the classes with
    their students (the step each is on, and the steps out of their path)."""
    ex = _exercise(exercise_id)
    rows = plans.entries(exercise_id)
    view = resets.overview(ex)
    courses = []
    for c in view["courses"]:
        students = []
        for s in c["students"]:
            out = plans.out_for(rows, c["course_id"], s["user_id"])
            students.append({**s, "out": {n: e["mode"] for n, e in out.items()},
                             "grading": plans.grading(ex, out)})
        class_out = plans.out_for(rows, c["course_id"], None)
        courses.append({"course_id": c["course_id"], "name": c["name"], "students": students,
                        "out": {n: {"mode": e["mode"], "points_mode": e["points_mode"]} for n, e in class_out.items()},
                        "grading": plans.grading(ex, class_out)})
    return {"exercise_id": exercise_id, "steps": plans.deps(ex), "courses": courses,
            "entries": [{**e, "label": steps.steps_of(ex)[e["step"] - 1].get("label") or str(e["step"])}
                        for e in rows if 1 <= e["step"] <= len(steps.steps_of(ex))]}


class Impact(BaseModel):
    steps: list[int] = Field(min_length=1, max_length=500)


@router.post("/exercises/{exercise_id}/plan/impact")
def plan_impact(exercise_id: str, req: Impact, teacher: dict = Depends(deps.require_teacher)):
    """Taking these steps out: the steps that need them, the core ones, what the package suggests."""
    return plans.impact(_exercise(exercise_id), req.steps)


class Who(BaseModel):
    # A class (course_id; '' or None = the students outside every course), or these students.
    course_id: Optional[str] = None
    user_ids: list[int] = Field(default_factory=list, max_length=5000)


class TakeOut(Who):
    steps: list[int] = Field(min_length=1, max_length=500)
    mode: str
    points_mode: str


@router.post("/exercises/{exercise_id}/plan")
def plan_take_out(exercise_id: str, req: TakeOut, teacher: dict = Depends(deps.require_teacher)):
    ex = _exercise(exercise_id)
    try:
        return plans.apply(ex, req.steps, req.mode, req.points_mode, req.course_id, req.user_ids or None,
                           by=teacher.get("id"))
    except ValueError as e:
        raise HTTPException(400, str(e))


class PutBack(Who):
    steps: list[int] = Field(min_length=1, max_length=500)


@router.post("/exercises/{exercise_id}/plan/restore")
def plan_restore(exercise_id: str, req: PutBack, teacher: dict = Depends(deps.require_teacher)):
    return plans.restore(_exercise(exercise_id), req.steps, req.course_id, req.user_ids or None)


class NeedItem(BaseModel):
    step: Any
    uses: str = ""


class StepDeps(BaseModel):
    needs: Optional[list[NeedItem]] = None
    if_removed: Optional[str] = None
    points: Optional[dict[str, int]] = None


@router.put("/exercises/{exercise_id}/steps/{n}/deps")
def set_step_deps(exercise_id: str, n: int, req: StepDeps, teacher: dict = Depends(deps.require_teacher)):
    """Save a step's dependencies: what it needs, what taking it out means, its points.
    A key left out stays as it is; an empty needs list or points removes them."""
    _exercise(exercise_id)
    updates: dict[str, Any] = {}
    if req.needs is not None:
        updates["needs"] = [{"step": x.step, **({"uses": x.uses} if x.uses.strip() else {})} for x in req.needs] or None
    if req.if_removed is not None:
        updates["if_removed"] = req.if_removed or None
    if req.points is not None:
        updates["points"] = req.points or None
    try:
        ex = exercises.set_step_keys(exercise_id, n, updates)
    except KeyError:
        raise HTTPException(404, "Unknown exercise")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return plans.deps(ex)[n - 1]

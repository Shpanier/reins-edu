"""New versions, for the dashboard's banner (backend/updates.py).

  GET  /api/updates         this version, the latest one, and the last update's result
  POST /api/updates/check   ask GitHub now instead of waiting for the daily check
  POST /api/updates/apply   "Update now": {"force": true} also during a class
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend import deps, updates

router = APIRouter()


class ApplyRequest(BaseModel):
    force: bool = False


@router.get("/updates")
def get_updates(teacher: dict = Depends(deps.require_teacher)):
    return updates.status()


@router.post("/updates/check")
def check_updates(teacher: dict = Depends(deps.require_teacher)):
    updates.check(force=True)
    return updates.status()


@router.post("/updates/apply")
def apply_update(req: ApplyRequest, teacher: dict = Depends(deps.require_teacher)):
    try:
        return updates.apply(force=req.force)
    except updates.UpdateError as e:
        code = 409 if e.reason in ("class_active", "busy", "none", "git", "launcher") else 502
        raise HTTPException(code, {"reason": e.reason, "message": e.message, **e.extra})

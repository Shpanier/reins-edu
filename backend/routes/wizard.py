"""The lab wizard (backend/wizard.py): a new lab from the lecturer's files or
idea, with the lecturer's own API key. Lecturer only.

  GET    /api/wizard                 the limits, and which providers have a key
  GET    /api/wizard/models?provider=anthropic|gemini   the models to choose from
  POST   /api/wizard/outline         multipart: files, idea, options (JSON) -> a job
  POST   /api/wizard/build           {job_id, steps, options?} -> the same job
  GET    /api/wizard/jobs/{job_id}   where the job is
  DELETE /api/wizard/jobs/{job_id}   cancel it and delete the uploaded files

A key the lecturer pastes in the wizard is saved with POST /api/settings/llm
and use_for_chat=false: it doesn't change the class chat's provider.
"""
import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

from backend import deps, doc_text, settings, wizard

router = APIRouter(prefix="/wizard")


def _job(job_id: str, teacher: dict) -> wizard.Job:
    try:
        return wizard.get(job_id, teacher["id"])
    except KeyError:
        raise HTTPException(404, "This wizard job no longer exists (it was cancelled, or an hour passed). "
                                 "Start again.")


@router.get("")
def status(teacher: dict = Depends(deps.require_teacher)):
    llm = settings.llm_status()
    return {
        "max_files": doc_text.MAX_FILES,
        "max_bytes": doc_text.MAX_BYTES,
        "kinds": sorted(doc_text.KINDS),
        "chat_provider": llm["provider"],
        "providers": llm["providers"],
        "claude_models": wizard.CLAUDE_MODELS,
    }


@router.get("/models")
async def list_models(provider: str, teacher: dict = Depends(deps.require_teacher)):
    if provider not in settings.PROVIDERS:
        raise HTTPException(422, "Unknown provider.")
    try:
        return await wizard.models(provider)
    except wizard.WizardError as e:
        raise HTTPException(e.status, str(e))


@router.post("/outline")
async def outline(
    files: list[UploadFile] = File(default=[]),
    idea: str = Form(""),
    options: str = Form("{}"),
    teacher: dict = Depends(deps.require_teacher),
):
    try:
        opts = wizard.Options(**json.loads(options or "{}"))
    except (ValueError, TypeError, ValidationError) as e:
        raise HTTPException(422, f"The wizard's options can't be read: {e}")
    if len(files) > doc_text.MAX_FILES:
        raise HTTPException(422, f"At most {doc_text.MAX_FILES} files.")
    uploads = []
    for f in files:
        data = await f.read(doc_text.MAX_BYTES + 1)
        if len(data) > doc_text.MAX_BYTES:
            raise HTTPException(413, f"{f.filename} is larger than {doc_text.MAX_BYTES // 1_000_000} MB.")
        uploads.append((f.filename or "file", data))
    try:
        # Reading a large PDF's text takes a while: not on the event loop the class uses.
        job = await asyncio.to_thread(wizard.start_outline, teacher["id"], uploads, idea, opts)
    except wizard.WizardError as e:
        raise HTTPException(e.status, str(e))
    wizard.launch(job, "outline")
    return job.view()


class OutlineStep(BaseModel):
    title: str = Field(max_length=300)
    summary: str = Field(default="", max_length=1000)


class BuildRequest(BaseModel):
    job_id: str
    steps: list[OutlineStep]
    # The options again, when the lecturer changed them (another model, say).
    options: Optional[wizard.Options] = None


@router.post("/build")
async def build(req: BuildRequest, teacher: dict = Depends(deps.require_teacher)):
    job = _job(req.job_id, teacher)
    try:
        wizard.start_build(job, [s.model_dump() for s in req.steps], req.options)
    except wizard.WizardError as e:
        raise HTTPException(e.status, str(e))
    return job.view()


@router.get("/jobs/{job_id}")
def job_state(job_id: str, teacher: dict = Depends(deps.require_teacher)):
    return _job(job_id, teacher).view()


@router.delete("/jobs/{job_id}")
async def cancel(job_id: str, teacher: dict = Depends(deps.require_teacher)):
    # async: the job's task is cancelled from the event loop's own thread.
    try:
        wizard.cancel(job_id, teacher["id"])
    except KeyError:
        pass  # gone already: nothing left to cancel
    return {"ok": True}

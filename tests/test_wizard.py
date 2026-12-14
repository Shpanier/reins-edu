"""The lab wizard (backend/wizard.py, routes/wizard.py): files or an idea ->
an outline -> the lecturer's edits -> the whole lab, checked, repaired once
and installed, not offered to any course. Every model call here is fake (no
network, no cost): call_model is replaced, or the HTTP client gets a fake
transport that answers as Claude's and Gemini's APIs do."""
import asyncio
import base64
import json
import os
import tempfile
import time

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.setdefault("GEMINI_API_KEY", "unused-in-wizard-tests")

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from backend import db, exercises, packages, pacing, settings, student_llm, wizard
from backend.main import app
from test_doc_text import make_docx, make_pdf, make_pptx  # noqa: E402 (tests/ is on the path)

LOCAL = ("127.0.0.1", 50000)
OPTIONS = {"language": "he", "kind": "class", "steps": "document", "quiz": True, "solution": True,
           "provider": "anthropic", "model": "claude-opus-5-5"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=LOCAL) as tc:
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Wiz T', 'WIZ-T', 'teacher')")
            c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Wiz S', 'WIZ-S', 'student')")
        yield tc


def _login(tc, code):
    return {"Authorization": f"Bearer {tc.post('/api/login', json={'code': code, 'password': code}).json()['token']}"}


@pytest.fixture()
def th(client):
    return _login(client, "WIZ-T")


class FakeModel:
    """Stands in for call_model: answers by task, and keeps what it was asked."""

    def __init__(self, **answers):
        self.answers = {k: list(v) if isinstance(v, list) else [v] for k, v in answers.items()}
        self.calls: list[dict] = []

    async def __call__(self, task, provider, model, system, parts, schema):
        self.calls.append({"task": task, "provider": provider, "model": model, "system": system,
                           "parts": parts, "schema": schema})
        answer = self.answers[task].pop(0) if len(self.answers[task]) > 1 else self.answers[task][0]
        if callable(answer):
            return await answer()
        if isinstance(answer, Exception):
            raise answer
        return json.loads(json.dumps(answer))


OUTLINE = {"title_en": "Loops lab", "title_he": "מעבדת לולאות", "steps": [
    {"title": "הכנה", "summary": "פותחים טרמינל ובודקים את גרסת פייתון."},
    {"title": "לולאה ראשונה", "summary": "מדפיסים ריבועים."},
    {"title": "רשימות", "summary": "עוברים על רשימה."},
]}


def lab(titles, wrong_check=False, sed=False):
    steps = []
    for i, title in enumerate(titles, 1):
        text = f"הריצו את `step{i}.py` והדביקו את הפלט.\n\n```bash\npython step{i}.py\n```\n"
        if sed:
            text += "\n```bash\nsed -i 's/a/b/' notes.txt\n```\n"
        check = f"^ok {i + 1}$" if wrong_check and i == 1 else f"^ok {i}$"
        steps.append({
            "label": f"A{i}", "title": title, "minutes": 5, "text": text,
            "expected": f"שלב {i} עובד", "expected_output": f"ok {i}",
            "expect_output": [{"match": check, "hint": f"השורה ok {i}"}],
            "quiz": [{"q": "מה עושה הלולאה?", "answer": "עוברת על המספרים.", "always": False}] if i == 2 else [],
            "solution": {"source": "document" if i == 1 else "model",
                         "path": [{"do": f"מריצים את step{i}.py", "code": f"python step{i}.py",
                                   "why": "כך רואים את הפלט.", "output": f"ok {i}"}],
                         "mistakes": ["שוכחים לשמור את הקובץ"], "say_in_class": "לשאול מה הלולאה מדפיסה."},
        })
    return {"exercise_id": "loops-lab", "title_en": "Loops lab", "title_he": "מעבדת לולאות", "language": "python",
            "brief_md": "ברוכים הבאים למעבדה.\n\nבסוף כל שלב לוחצים \"סיימתי\" ומדביקים את הפלט.",
            "welcome_suggestions": ["אני תקוע. אפשר רמז?"], "tutor_notes": "לא לגלות את הפלט הצפוי.",
            "teacher_notes": "להכין מחשב עם פייתון.", "steps": steps,
            "files": [{"name": "starter.py", "content": "print('start')\n"}]}


def _wait(client, th, job_id, timeout=20.0):
    deadline = time.time() + timeout
    view = None
    while time.time() < deadline:
        view = client.get(f"/api/wizard/jobs/{job_id}", headers=th).json()
        if view["state"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError(f"the job is still running: {view}")


def _upload(client, th, files=(), idea="", options=None):
    return client.post("/api/wizard/outline", headers=th, data={"idea": idea, "options": json.dumps(options or OPTIONS)},
                       files=[("files", f) for f in files])


DOCX = ("L04-loops.docx", make_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
PPTX = ("slides.pptx", make_pptx(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")
PDF = ("worksheet.pdf", make_pdf("Worksheet for loops"), "application/pdf")


# --- the whole flow --------------------------------------------------------------------


def test_files_to_outline_to_an_installed_lab(client, th, monkeypatch):
    titles = ["הכנה", "לולאה ראשונה (מתוקן)", "שלב חדש"]
    fake = FakeModel(outline=OUTLINE, build=lab(titles, wrong_check=True), repair=lab(titles))
    monkeypatch.setattr(wizard, "call_model", fake)

    r = _upload(client, th, [DOCX, PPTX, PDF], idea="מעבדה על לולאות for ב-Python.")
    assert r.status_code == 200, r.text
    job = _wait(client, th, r.json()["id"])
    assert job["state"] == "ready" and [s["title"] for s in job["outline"]["steps"]] == [s["title"] for s in OUTLINE["steps"]]
    assert [f["name"] for f in job["files"]] == ["L04-loops.docx", "slides.pptx", "worksheet.pdf"]
    assert job["files"][2]["as"] == "pdf" and "text" not in job["files"][0]

    # What the model got: the PDF as it is, the Word and PowerPoint text, the idea.
    asked = fake.calls[0]
    assert asked["task"] == "outline" and asked["model"] == "claude-opus-5-5"
    assert asked["parts"][0] == {"type": "pdf", "name": "worksheet.pdf", "data": PDF[1]}
    material = asked["parts"][1]["text"]
    assert "# Lab 3: loops" in material and "## Slide 1" in material and "Ask who used git before" in material
    assert "מעבדה על לולאות" in material and "LANGUAGE: Hebrew" in asked["system"]

    # The lecturer renames step 2, deletes step 3 and adds one.
    steps = [OUTLINE["steps"][0], {"title": titles[1], "summary": "מדפיסים ריבועים."},
             {"title": titles[2], "summary": "משהו חדש."}]
    r = client.post("/api/wizard/build", headers=th, json={"job_id": job["id"], "steps": steps})
    assert r.status_code == 200, r.text
    done = _wait(client, th, job["id"])
    assert done["state"] == "done", done["error"]
    assert [c["task"] for c in fake.calls] == ["outline", "build", "repair"]
    assert "1. הכנה" in fake.calls[1]["parts"][-1]["text"] and "3. שלב חדש: משהו חדש." in fake.calls[1]["parts"][-1]["text"]
    # The repair got the problem the check found, and not the material again.
    repair = fake.calls[2]["parts"]
    assert len(repair) == 1 and "doesn't pass the step's own output checks" in repair[0]["text"]

    res = done["result"]
    eid = res["exercise_id"]
    assert eid == "loops-lab" and res["repaired"] and res["solutions"] == 3 and res["solutions_checked"] == 3
    folder = packages.exercises_dir() / eid
    ex = exercises.get(eid)
    assert ex["source"] == "package" and ex["pacing"] == "class" and ex["open_steps"] == 1
    assert [s["title"] for s in ex["steps"]] == titles
    assert ex["steps"][0]["solution"]["source"] == "document" and ex["steps"][0]["solution"]["checked"] is True
    assert ex["steps"][1]["quiz"][0]["always"] is False
    student_file = (folder / "exercise.yaml").read_text(encoding="utf-8")
    for secret in ("solution", "expected", "expect_output", "שוכחים לשמור", "quiz"):
        assert secret not in student_file
    teacher = yaml.safe_load((folder / "teacher.yaml").read_text(encoding="utf-8"))
    assert teacher["notes"].startswith("להכין") and teacher["steps"][2]["solution"]["path"][0]["output"] == "ok 3\n"
    assert (folder / "files" / "starter.py").read_text(encoding="utf-8") == "print('start')\n"
    # The originals and a note on where the lab came from; the temporary folder is gone.
    assert sorted(p.name for p in (folder / "source").iterdir()) == ["L04-loops.docx", "slides.pptx", "worksheet.pdf"]
    note = (folder / "source.md").read_text(encoding="utf-8")
    assert "L04-loops.docx" in note and "3. שלב חדש: משהו חדש." in note
    assert not (packages.DATA_DIR / ".wizard" / job["id"]).exists()
    # No course offers it: students see it only once the lecturer ticks it in a course.
    with db.conn() as c:
        assert c.execute("SELECT 1 FROM course_exercises WHERE exercise_id = ?", (eid,)).fetchone() is None
    assert exercises.active_id() != eid
    # Nothing of the lab's sources is served.
    for name in ("L04-loops.docx", "slides.pptx", "worksheet.pdf", "source.md", "teacher.yaml"):
        assert client.get(f"/api/files/{name}").status_code == 404
    assert client.get("/api/files/starter.py").status_code == 200

    # A second lab from the same answer gets an id of its own.
    fake2 = FakeModel(outline=OUTLINE, build=lab(["אחד"]))
    monkeypatch.setattr(wizard, "call_model", fake2)
    job2 = _wait(client, th, _upload(client, th, idea="עוד מעבדה").json()["id"])
    client.post("/api/wizard/build", headers=th, json={"job_id": job2["id"], "steps": [{"title": "אחד"}]})
    done2 = _wait(client, th, job2["id"])
    assert done2["state"] == "done" and done2["result"]["exercise_id"] == "loops-lab-2"
    assert not done2["result"]["repaired"]


def test_a_lab_that_fails_the_check_twice_is_not_installed(client, th, monkeypatch):
    bad = lab(["אחד", "שניים"], sed=True)
    bad["exercise_id"] = "sed-lab"
    fake = FakeModel(outline=OUTLINE, build=bad, repair=bad)
    monkeypatch.setattr(wizard, "call_model", fake)
    job = _wait(client, th, _upload(client, th, idea="sed").json()["id"])
    client.post("/api/wizard/build", headers=th, json={"job_id": job["id"], "steps": [{"title": "אחד"}, {"title": "שניים"}]})
    done = _wait(client, th, job["id"])
    assert done["state"] == "error" and done["error"]["code"] == "invalid_package"
    assert any("sed -i" in d for d in done["error"]["details"])
    assert [c["task"] for c in fake.calls] == ["outline", "build", "repair"]
    assert "sed-lab" not in {e["exercise_id"] for e in exercises.all()}
    assert not (packages.exercises_dir() / "sed-lab").exists()
    # The draft is gone; the uploads wait for another try, until the wizard is closed.
    folder = packages.DATA_DIR / ".wizard" / job["id"]
    assert not (folder / "package").exists() and (folder / "uploads").is_dir()
    good = lab(["אחד", "שניים"])
    good["exercise_id"] = "sed-lab"
    monkeypatch.setattr(wizard, "call_model", FakeModel(build=good))
    r = client.post("/api/wizard/build", headers=th, json={"job_id": job["id"], "steps": [{"title": "אחד"}, {"title": "שניים"}]})
    assert r.status_code == 200, r.text
    assert _wait(client, th, job["id"])["state"] == "done" and exercises.get("sed-lab")
    assert not folder.exists()


def test_a_model_error_is_reported_with_its_code(client, th, monkeypatch):
    fake = FakeModel(outline=wizard.ModelError("rate_limited", "Claude says the key reached its limit for now."))
    monkeypatch.setattr(wizard, "call_model", fake)
    job = _wait(client, th, _upload(client, th, idea="x").json()["id"])
    assert job["state"] == "error" and job["error"]["code"] == "rate_limited"
    assert client.post("/api/wizard/build", headers=th,
                       json={"job_id": job["id"], "steps": [{"title": "a"}]}).status_code == 409


def test_homework_opens_every_step_and_no_solution_when_not_asked(client, th, monkeypatch):
    built = lab(["אחד", "שניים"])
    built["exercise_id"] = "homework-lab"
    fake = FakeModel(outline=OUTLINE, build=built)
    monkeypatch.setattr(wizard, "call_model", fake)
    opts = {**OPTIONS, "kind": "homework", "solution": False, "quiz": False, "language": "en"}
    job = _wait(client, th, _upload(client, th, idea="homework", options=opts).json()["id"])
    assert "LANGUAGE: English" in fake.calls[0]["system"] and "homework" in fake.calls[0]["system"]
    client.post("/api/wizard/build", headers=th, json={"job_id": job["id"], "steps": [{"title": "a"}, {"title": "b"}]})
    done = _wait(client, th, job["id"])
    assert done["state"] == "done", done["error"]
    ex = exercises.get("homework-lab")
    assert ex["open_steps"] == 2 and not any("solution" in s or "quiz" in s for s in ex["steps"])


def test_a_lab_on_another_subject_has_steps_with_nothing_to_run(client, th, monkeypatch):
    """Not every lab is about programming: a step with nothing to run has no output to paste."""
    built = lab(["קוראים את המקרה"])
    built.update(exercise_id="contract-case", language="", files=[])
    built["steps"][0].update(
        text="קראו את החוזה, וסמנו את הסעיף שהופר.\n\nכשסיימתם, לחצו \"סיימתי\".",
        expected="סעיף 4", expected_output="", expect_output=[],
        solution={"source": "model", "path": [{"do": "מוצאים את סעיף 4", "code": "", "why": "הוא קובע את המועד.",
                                               "output": ""}], "mistakes": [], "say_in_class": ""})
    fake = FakeModel(outline=OUTLINE, build=built)
    monkeypatch.setattr(wizard, "call_model", fake)
    job = _wait(client, th, _upload(client, th, idea="ניתוח חוזה").json()["id"])
    system = fake.calls[0]["system"]
    assert "A lab can be on any subject" in system and "programming labs" not in system
    assert "never invent a command" in system
    client.post("/api/wizard/build", headers=th, json={"job_id": job["id"], "steps": [{"title": "קוראים את המקרה"}]})
    done = _wait(client, th, job["id"])
    assert done["state"] == "done", done["error"]
    assert not done["result"]["repaired"] and [c["task"] for c in fake.calls] == ["outline", "build"]
    ex = exercises.get("contract-case")
    assert "language" not in ex or not ex["language"]
    assert pacing.output_rules(ex["steps"][0]) == []      # the chat asks only to click Done


def test_cancel_stops_the_job_and_deletes_the_uploads(client, th, monkeypatch):
    async def slow():
        await asyncio.sleep(30)
        return OUTLINE

    monkeypatch.setattr(wizard, "call_model", FakeModel(outline=slow))
    job = _upload(client, th, [DOCX]).json()
    folder = packages.DATA_DIR / ".wizard" / job["id"]
    assert (folder / "uploads" / "L04-loops.docx").is_file()
    assert client.delete(f"/api/wizard/jobs/{job['id']}", headers=th).json() == {"ok": True}
    assert not folder.exists()
    assert client.get(f"/api/wizard/jobs/{job['id']}", headers=th).status_code == 404


def test_uploads_are_deleted_after_an_hour(client, th, monkeypatch):
    monkeypatch.setattr(wizard, "call_model", FakeModel(outline=OUTLINE))
    job = _wait(client, th, _upload(client, th, [DOCX]).json()["id"])
    folder = packages.DATA_DIR / ".wizard" / job["id"]
    assert folder.is_dir()
    wizard._JOBS[job["id"]].updated = time.time() - wizard.JOB_TTL - 1
    # A folder a stopped server left behind, also more than an hour old.
    stale = packages.DATA_DIR / ".wizard" / "left-behind"
    stale.mkdir(parents=True)
    os.utime(stale, (time.time() - 7200, time.time() - 7200))
    assert client.get(f"/api/wizard/jobs/{job['id']}", headers=th).status_code == 404
    assert not folder.exists() and not stale.exists()


# --- what the wizard accepts ------------------------------------------------------------


def test_upload_limits(client, th, monkeypatch):
    monkeypatch.setattr(wizard, "call_model", FakeModel(outline=OUTLINE))
    assert _upload(client, th).status_code == 422  # neither files nor an idea
    six = [(f"f{i}.docx", DOCX[1], DOCX[2]) for i in range(6)]
    assert _upload(client, th, six).status_code == 422
    r = _upload(client, th, [("notes.txt", b"hello", "text/plain")])
    assert r.status_code == 422 and "isn't a Word" in r.json()["detail"]
    r = _upload(client, th, [("fake.pdf", b"PK\x03\x04", "application/pdf")])
    assert r.status_code == 422
    big = ("big.pdf", b"%PDF-1.4\n" + b"0" * (20_000_001), "application/pdf")
    assert _upload(client, th, [big]).status_code == 413
    assert _upload(client, th, idea="x", options={**OPTIONS, "steps": "7"}).status_code == 422
    assert _upload(client, th, idea="x", options={**OPTIONS, "provider": "gemini"}).status_code == 422
    assert _upload(client, th, idea="x", options={**OPTIONS, "model": "../../etc"}).status_code == 422
    # More text than one request may carry.
    monkeypatch.setattr(wizard, "TEXT_BUDGET", 100)
    r = _upload(client, th, [DOCX])
    assert r.status_code == 422 and "characters of text" in r.json()["detail"]
    # Nothing was left behind by the refused uploads.
    root = packages.DATA_DIR / ".wizard"
    assert not any((p / "uploads" / "notes.txt").exists() for p in root.iterdir()) if root.is_dir() else True


def test_every_route_needs_a_lecturer(client):
    student = _login(client, "WIZ-S")
    calls = [("GET", "/api/wizard"), ("GET", "/api/wizard/models?provider=anthropic"),
             ("POST", "/api/wizard/outline"), ("POST", "/api/wizard/build"),
             ("GET", "/api/wizard/jobs/abc"), ("DELETE", "/api/wizard/jobs/abc")]
    for method, path in calls:
        assert client.request(method, path).status_code == 401, path
        assert client.request(method, path, headers=student).status_code == 403, path


def test_another_lecturers_job_is_not_found(client, th, monkeypatch):
    monkeypatch.setattr(wizard, "call_model", FakeModel(outline=OUTLINE))
    job = _wait(client, th, _upload(client, th, idea="x").json()["id"])
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO users (username, login_code, role) VALUES ('Wiz T2', 'WIZ-T2', 'teacher')")
    other = _login(client, "WIZ-T2")
    assert client.get(f"/api/wizard/jobs/{job['id']}", headers=other).status_code == 404
    assert client.post("/api/wizard/build", headers=other,
                       json={"job_id": job["id"], "steps": [{"title": "a"}]}).status_code == 404


# --- keys and models ---------------------------------------------------------------------


def test_a_key_saved_in_the_wizard_keeps_the_chats_provider(client, th, monkeypatch):
    async def works(provider_id, key):
        return {"ok": True, "model_ok": True, "message": "The key works."}

    monkeypatch.setattr(settings, "test_key", works)
    before = {k: os.environ.get(k) for k in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "CLAUDE_MODEL")}
    chat_before = (student_llm.PROVIDER, student_llm.MODEL)
    try:
        r = client.post("/api/settings/llm", headers=th,
                        json={"provider": "anthropic", "api_key": "sk-ant-wizard-0000-1234", "use_for_chat": False})
        assert r.status_code == 200, r.text
        assert "sk-ant-wizard" not in r.text and r.json()["llm"]["provider"] == settings.provider()
        saved = settings.env_file().read_text(encoding="utf-8")
        assert "ANTHROPIC_API_KEY=sk-ant-wizard-0000-1234" in saved
        assert os.environ.get("LLM_PROVIDER") == before["LLM_PROVIDER"]
        assert os.environ.get("CLAUDE_MODEL") == before["CLAUDE_MODEL"]
        assert (student_llm.PROVIDER, student_llm.MODEL) == chat_before
        got = client.get("/api/wizard", headers=th).json()
        claude = next(p for p in got["providers"] if p["id"] == "anthropic")
        assert claude["key_set"] and claude["key_hint"] == "…1234" and "sk-ant" not in json.dumps(got)
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        settings.reconfigure()


def test_claude_models(client, th):
    got = client.get("/api/wizard/models?provider=anthropic", headers=th).json()
    assert [m["id"] for m in got["models"]] == ["claude-opus-5-5", "claude-sonnet-5-5"]
    assert got["default"] == "claude-opus-5-5"
    assert client.get("/api/wizard/models?provider=openai", headers=th).status_code == 422


def test_gemini_models_come_from_the_keys_own_list(client, th, monkeypatch):
    listed = [
        {"id": "gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
        {"id": "gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"], "displayName": "Gemini 3.8 Flash"},
        {"id": "gemini-3.1-pro-preview", "supportedGenerationMethods": ["generateContent"]},
        {"id": "gemini-4-hydrogen", "supportedGenerationMethods": ["generateContent"],
         "description": "Cutting-edge intelligence, with speed and efficiency for everyday coding."},
        {"id": "gemini-4-carbon", "supportedGenerationMethods": ["generateContent", "countTokens"],
         "description": "Our strongest reasoning model, built for complex software engineering."},
        {"id": "gemini-4-argon", "supportedGenerationMethods": ["generateContent"],
         "description": "Our efficient frontier reasoning model, faster than Carbon."},
        {"id": "gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]},
        {"id": "gemini-3.8-flash-tts", "supportedGenerationMethods": ["generateContent"]},
        {"id": "gemini-3-pro-image", "supportedGenerationMethods": ["generateContent"]},
        {"id": "gemma-3-27b-it", "supportedGenerationMethods": ["generateContent"]},
    ]
    seen = {}

    async def fake_fetch(provider_id, key, timeout=15):
        seen["provider"] = provider_id
        return 200, listed

    monkeypatch.setattr(settings, "fetch_models", fake_fetch)
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test-key")
    got = client.get("/api/wizard/models?provider=gemini", headers=th).json()
    ids = [m["id"] for m in got["models"]]
    assert got["default"] == "gemini-4-carbon" and ids[0] == "gemini-4-carbon"
    assert set(ids) == {"gemini-4-carbon", "gemini-4-hydrogen", "gemini-4-argon", "gemini-3.1-pro-preview",
                        "gemini-3.8-flash", "gemini-2.5-pro"}
    assert ids.index("gemini-3.1-pro-preview") < ids.index("gemini-3.8-flash") < ids.index("gemini-2.5-pro")
    assert next(m for m in got["models"] if m["id"] == "gemini-3.8-flash")["label"] == "Gemini 3.8 Flash"

    async def refused(provider_id, key, timeout=15):
        return 400, []

    monkeypatch.setattr(settings, "fetch_models", refused)
    assert client.get("/api/wizard/models?provider=gemini", headers=th).status_code == 502
    monkeypatch.delenv("GEMINI_API_KEY")
    got = client.get("/api/wizard/models?provider=gemini", headers=th).json()
    assert got == {"provider": "gemini", "key_set": False, "models": [], "default": None}


# --- the requests themselves, against fake Claude and Gemini servers ---------------------


def _sse(*events) -> bytes:
    return b"".join(f"event: {e.get('type', 'message')}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def _claude_answer(obj: dict, stop: str = "end_turn") -> bytes:
    text = json.dumps(obj, ensure_ascii=False)
    half = len(text) // 2
    return _sse(
        {"type": "message_start", "message": {"id": "msg_1", "model": "claude-opus-5-5"}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "{not json"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "ping"},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text[:half]}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text[half:]}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 10}},
        {"type": "message_stop"},
    )


@pytest.fixture()
def fake_http(monkeypatch):
    """Route the wizard's HTTP calls to `fake_http.answers` (one per request, in
    order) and record the requests."""
    class Fake:
        answers: list = []
        requests: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        Fake.requests.append(request)
        status, body = Fake.answers.pop(0)
        return httpx.Response(status, content=body, headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(wizard, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(wizard, "_RETRY_WAIT", 0.0)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-not-a-real-key")
    Fake.answers, Fake.requests = [], []
    return Fake


PARTS = [{"type": "pdf", "name": "a.pdf", "data": b"%PDF-1.4 fake"}, {"type": "text", "text": "THE MATERIAL"}]


def _call(provider, task="build", model=None):
    model = model or ("claude-opus-5-5" if provider == "anthropic" else "gemini-4-carbon")
    return asyncio.run(wizard.call_model(task, provider, model, "SYSTEM", PARTS, wizard.OUTLINE_SCHEMA))


def test_claude_request_and_streamed_json(fake_http):
    beta_refused = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message":
                               "Unexpected value(s) `server-side-fallback-2026-07-01` for the `anthropic-beta` header."}})
    fake_http.answers = [(400, beta_refused.encode()), (529, b'{"type":"error","error":{"type":"overloaded_error"}}'),
                         (200, _claude_answer(OUTLINE))]
    assert _call("anthropic") == OUTLINE
    first, _, last = fake_http.requests
    assert str(first.url) == wizard.CLAUDE_URL
    assert first.headers["x-api-key"] == "sk-ant-not-a-real-key" and first.headers["anthropic-version"] == "2023-06-01"
    assert first.headers["anthropic-beta"] == wizard.CLAUDE_FALLBACK_BETA
    body = json.loads(first.content)
    assert body["fallbacks"] == "default" and body["stream"] is True
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 96_000
    assert body["output_config"] == {"effort": "high", "format": {"type": "json_schema", "schema": wizard.OUTLINE_SCHEMA}}
    assert body["system"] == "SYSTEM" and "thinking" not in body and "tool_choice" not in body
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                         "data": base64.standard_b64encode(b"%PDF-1.4 fake").decode()}}
    assert content[1] == {"type": "text", "text": "THE MATERIAL"}
    # Without the beta on this account: the same request, without fallbacks.
    assert "anthropic-beta" not in last.headers and "fallbacks" not in json.loads(last.content)


@pytest.mark.parametrize("answer, code", [
    ((401, b'{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}'), "key_refused"),
    ((404, b'{"type":"error","error":{"type":"not_found_error","message":"model: claude-x"}}'), "model_unavailable"),
    ((200, _claude_answer(OUTLINE, stop="max_tokens")), "too_long"),
    ((200, _claude_answer({}, stop="refusal")), "refused"),
    ((200, _sse({"type": "message_start", "message": {}},
                {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})), "overloaded"),
    ((200, _sse({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "not json"}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}})), "bad_output"),
])
def test_claude_errors_say_what_happened(fake_http, answer, code):
    fake_http.answers = [answer]
    with pytest.raises(wizard.ModelError) as e:
        _call("anthropic")
    assert e.value.code == code
    assert "sk-ant-not-a-real-key" not in str(e.value)


def test_claude_rate_limit_is_retried_then_reported(fake_http):
    limited = (429, b'{"type":"error","error":{"type":"rate_limit_error","message":"Number of request tokens has exceeded your per-minute rate limit"}}')
    fake_http.answers = [limited, limited, limited]
    with pytest.raises(wizard.ModelError) as e:
        _call("anthropic")
    assert e.value.code == "rate_limited" and len(fake_http.requests) == 3


def test_no_key_no_call(fake_http, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(wizard.ModelError) as e:
        _call("anthropic")
    assert e.value.code == "no_key" and not fake_http.requests


def _gemini_chunks(obj: dict, finish: str = "STOP") -> bytes:
    text = json.dumps(obj, ensure_ascii=False)
    chunks = [
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "thinking about it", "thought": True},
                                                               {"text": text[:20]}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": text[20:]}]}, "finishReason": finish}],
         "usageMetadata": {"totalTokenCount": 9}},
    ]
    return b"".join(f"data: {json.dumps(c)}\n\n".encode() for c in chunks)


def test_gemini_request_and_streamed_json(fake_http):
    fake_http.answers = [(200, _gemini_chunks(OUTLINE))]
    assert _call("gemini") == OUTLINE
    req = fake_http.requests[0]
    assert str(req.url) == f"{wizard.GEMINI_BASE}/gemini-4-carbon:streamGenerateContent?alt=sse"
    assert req.headers["x-goog-api-key"] == "gm-not-a-real-key" and "key=" not in str(req.url)
    body = json.loads(req.content)
    assert body["system_instruction"] == {"parts": [{"text": "SYSTEM"}]}
    parts = body["contents"][0]["parts"]
    assert parts[0] == {"inline_data": {"mime_type": "application/pdf",
                                        "data": base64.standard_b64encode(b"%PDF-1.4 fake").decode()}}
    assert parts[1] == {"text": "THE MATERIAL"}
    assert body["generationConfig"] == {"responseMimeType": "application/json",
                                        "responseJsonSchema": wizard.OUTLINE_SCHEMA}


def test_gemini_without_schema_support_gets_the_schema_in_the_prompt(fake_http):
    refused = json.dumps({"error": {"code": 400, "message": "Invalid JSON payload: Unknown name responseJsonSchema "
                                                           "(schema not supported)", "status": "INVALID_ARGUMENT"}})
    fake_http.answers = [(400, refused.encode()), (200, _gemini_chunks(OUTLINE))]
    assert _call("gemini") == OUTLINE
    body = json.loads(fake_http.requests[1].content)
    assert body["generationConfig"] == {"responseMimeType": "application/json"}
    assert "JSON Schema" in body["contents"][0]["parts"][-1]["text"]


@pytest.mark.parametrize("answer, code", [
    ((400, b'{"error":{"code":400,"message":"API key not valid. Please pass a valid API key.","status":"INVALID_ARGUMENT"}}'),
     "key_refused"),
    ((429, b'{"error":{"code":429,"message":"Resource has been exhausted","status":"RESOURCE_EXHAUSTED"}}'),
     "rate_limited"),
    ((200, _gemini_chunks(OUTLINE, finish="SAFETY")), "refused"),
    ((200, _gemini_chunks(OUTLINE, finish="MAX_TOKENS")), "too_long"),
    ((200, b'data: {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}\n\n'), "refused"),
])
def test_gemini_errors_say_what_happened(fake_http, answer, code):
    fake_http.answers = [answer] * 3
    with pytest.raises(wizard.ModelError) as e:
        _call("gemini")
    assert e.value.code == code and "gm-not-a-real-key" not in str(e.value)


def test_pdfs_beyond_one_request_go_as_text(client, th, monkeypatch):
    monkeypatch.setattr(wizard, "call_model", FakeModel(outline=OUTLINE))
    monkeypatch.setitem(wizard._PDF_BUDGET, "anthropic", len(PDF[1]) + 10)
    second = ("second.pdf", make_pdf("The second worksheet"), "application/pdf")
    job = _wait(client, th, _upload(client, th, [PDF, second]).json()["id"])
    ways = {f["name"]: f["as"] for f in job["files"]}
    assert ways == {"worksheet.pdf": "pdf", "second.pdf": "text"}
    parts = wizard._source_parts(wizard._JOBS[job["id"]])
    assert [p["type"] for p in parts] == ["pdf", "text"] and "The second worksheet" in parts[1]["text"]
    client.delete(f"/api/wizard/jobs/{job['id']}", headers=th)

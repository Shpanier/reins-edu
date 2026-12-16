"""Exercise packages: one folder per exercise, in the lecturer's data folder
(backend/datadir.py: REINS_DATA_DIR, ../ReinsPrivateData, or data/). The
folder is the source of truth: the server loads it, the dashboard writes its
edits back into it, and nothing in it goes to git.

    ReinsPrivateData/exercises/<exercise_id>/
      exercise.yaml   what students and the tutor see (same keys as config/exercises/*.yaml;
                      `variants` is optional)
      teacher.yaml    teacher-only, per step: expected, os_check, evidence, questions, and for a
                      class-paced lab (backend/pacing.py) expect_output and quiz; the guided
                      solution (solution); and notes
      faq.yaml        the question bank (backend/bank.py), optional
      files/          what students download: served as one zip (`download:` in exercise.yaml,
                      default <exercise_id>.zip) and file by file, at /api/files/<name>
      solution/       the lecturer's solution; never served
      source/         the files a lab was built from (the dashboard's wizard); never served
      source.md       where it came from (slides, a Word file); never served

Packages are built in the dashboard's wizard (backend/wizard.py) from the
lecturer's files or idea, or written in the lecturer's own Claude Code session
and installed with the MCP tool push_exercise; either way they pass
validate_package() and install_folder() installs them.
"""
import copy
import io
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Optional

import yaml

from backend import bank, datadir, portability, terminal, textutil

logger = logging.getLogger(__name__)

_REPO = Path(__file__).resolve().parent.parent
DATA_DIR = datadir.data_dir()

EXERCISE_FILE = "exercise.yaml"
TEACHER_FILE = "teacher.yaml"
FAQ_FILE = "faq.yaml"
FILES_DIR = "files"
# Teacher-only step keys: kept in teacher.yaml, never sent to students or the tutor.
# expected: the answer in words; expected_output: what the step's commands print
# (the teacher compares a student's pasted output with it); expect_output: the
# checks a pasted output must pass (backend/pacing.py); solution: the guided
# solution, for the lecturer only (see SOLUTION_KEYS).
TEACHER_STEP_KEYS = ("expected", "expected_output", "os_check", "evidence", "questions",
                     "expect_output", "quiz", "solution",
                     # What a step needs, what taking it out means, its points (backend/plans.py).
                     "needs", "if_removed", "points")
# A step's guided solution (teacher.yaml), the lecturer's preparation for class:
#   source: document | model   the lecturer's file had the solution, or the model wrote it
#   checked: true | false      the output in `path` passes the step's expect_output checks
#   path: [{do, code, why, output}]   what to do, in order (do is required)
#   mistakes: [...]            common mistakes
#   say_in_class: ...          what to ask or stress in class
# Neither the students nor the tutor ever get it.
SOLUTION_KEYS = ("source", "checked", "path", "mistakes", "say_in_class")
SOLUTION_SOURCES = ("document", "model")
SOLUTION_PATH_KEYS = ("do", "code", "why", "output")
# About this many questions in the question bank cover most of what a class asks.
BANK_TARGET = 50
# A longer opening message draws a warning (a class lab's has 100 to 350).
BRIEF_WORDS = 600
_IMPLICIT_VARIANT = {"id": "default", "params": {}, "test_inputs": []}


def exercises_dir() -> Path:
    return DATA_DIR / "exercises"


def stamped(folder: Path, name: str, suffix: str = "") -> Path:
    """folder/<name>-<date-time><suffix> that doesn't exist yet: a second one in
    the same second gets -2, -3, ... instead of overwriting the first."""
    base = f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    path, n = folder / f"{base}{suffix}", 2
    while path.exists():
        path, n = folder / f"{base}-{n}{suffix}", n + 1
    return path


def package_dirs() -> list[Path]:
    root = exercises_dir()
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / EXERCISE_FILE).is_file()
                  and not p.name.startswith("."))


def _read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_package(path: Path) -> dict[str, Any]:
    """The exercise dict of one package folder: exercise.yaml with teacher.yaml's
    step fields merged in and faq.yaml as ex["faq"]. Raises ValueError with a
    readable message on a problem."""
    path = Path(path)
    try:
        data = _read_yaml(path / EXERCISE_FILE)
    except FileNotFoundError:
        raise ValueError(f"{path.name}: no {EXERCISE_FILE}")
    except yaml.YAMLError as e:
        raise ValueError(f"{path.name}/{EXERCISE_FILE}: not valid YAML ({e})")
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}/{EXERCISE_FILE}: must be a mapping of keys")

    teacher = {}
    if (path / TEACHER_FILE).is_file():
        try:
            teacher = _read_yaml(path / TEACHER_FILE) or {}
        except yaml.YAMLError as e:
            raise ValueError(f"{path.name}/{TEACHER_FILE}: not valid YAML ({e})")
        if not isinstance(teacher, dict):
            raise ValueError(f"{path.name}/{TEACHER_FILE}: must be a mapping of keys")
    steps = data.get("steps") or []
    for n, extra in _teacher_steps(teacher, len(steps), path.name).items():
        steps[n - 1] = {**steps[n - 1], **extra}
    if teacher.get("notes"):
        data["teacher_notes"] = teacher["notes"]

    if (path / FAQ_FILE).is_file():
        try:
            data["faq"] = bank.normalize_entries(_read_yaml(path / FAQ_FILE), f"{path.name}/{FAQ_FILE}")
        except yaml.YAMLError as e:
            raise ValueError(f"{path.name}/{FAQ_FILE}: not valid YAML ({e})")

    if not data.get("variants"):
        data["variants"] = [dict(_IMPLICIT_VARIANT)]
        data["implicit_variant"] = True
    files = path / FILES_DIR
    if files.is_dir() and any(files.iterdir()):
        data["files_dir"] = str(files)
        data["download_name"] = data.get("download") or f"{data.get('exercise_id', path.name)}.zip"
    data["source"] = "package"
    data["edited"] = False
    data["package_dir"] = str(path)
    data.setdefault("param_labels", [])
    data.setdefault("scaffold_filename", None)
    return data


def _teacher_steps(teacher: dict, count: int, where: str) -> dict[int, dict]:
    """teacher.yaml's `steps`, as {step number: teacher-only fields}: a list in
    step order, or a mapping keyed by step number."""
    raw = teacher.get("steps") or []
    if isinstance(raw, list):
        items = {i: s for i, s in enumerate(raw, 1)}
    elif isinstance(raw, dict):
        items = {int(k): v for k, v in raw.items()}
    else:
        raise ValueError(f"{where}/{TEACHER_FILE}: steps must be a list or a mapping")
    out = {}
    for n, fields in items.items():
        if not 1 <= n <= count:
            raise ValueError(f"{where}/{TEACHER_FILE}: step {n} doesn't exist (the exercise has {count})")
        if fields is None:
            continue
        if not isinstance(fields, dict):
            raise ValueError(f"{where}/{TEACHER_FILE}: step {n} must be a mapping")
        unknown = set(fields) - set(TEACHER_STEP_KEYS)
        if unknown:
            raise ValueError(f"{where}/{TEACHER_FILE}: step {n} has unknown key(s) {', '.join(sorted(unknown))} "
                             f"(use {', '.join(TEACHER_STEP_KEYS)})")
        out[n] = fields
    return out


# --- validation -----------------------------------------------------------------

_INLINE_CODE = re.compile(r"`[^`]*`")
# A Latin identifier that should be in backticks inside Hebrew prose: snake_case,
# dotted names, calls.
_BARE_IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:_[A-Za-z0-9_]+|\.[A-Za-z_][A-Za-z0-9_]*|\(\))")


def validate_package(path: Path) -> dict[str, Any]:
    """Everything worth knowing before an exercise reaches a class: errors (it
    won't load), warnings (it will, but something is likely wrong) and a summary."""
    from backend import exercises, pacing  # the one exercise validator (circular at import time)

    path = Path(path).expanduser()
    errors: list[str] = []
    warnings: list[str] = []
    try:
        ex = load_package(path)
        exercises.validate(ex, path.name)
    except ValueError as e:
        return {"ok": False, "errors": [str(e)], "warnings": [], "summary": {"folder": str(path)}}

    if ex["exercise_id"] != path.name:
        warnings.append(f"the folder is named '{path.name}' but exercise_id is '{ex['exercise_id']}'; "
                        f"it will be installed as '{ex['exercise_id']}'")
    steps = ex.get("steps") or []
    for i, st in enumerate(steps, 1):
        if not str(st.get("expected") or "").strip():
            warnings.append(f"step {i} has no expected answer in {TEACHER_FILE}: the teacher will have "
                            "nothing to compare with")
        for rule in st.get("evidence") or []:
            try:
                re.compile(rule["command"])
                if rule.get("expect"):
                    re.compile(rule["expect"])
            except (re.error, KeyError, TypeError) as e:
                errors.append(f"step {i}: evidence rule is broken ({e})")
        if st.get("minutes") is not None and not isinstance(st.get("minutes"), (int, float)):
            errors.append(f"step {i}: minutes must be a number")
        for rule in st.get("expect_output") or []:
            pattern = rule.get("match") if isinstance(rule, dict) else rule
            try:
                re.compile(pattern)
            except (re.error, TypeError) as e:
                errors.append(f"step {i}: expect_output pattern {pattern!r} is broken ({e})")
        for q in st.get("quiz") or []:
            if not (isinstance(q, str) and q.strip()) and not (isinstance(q, dict) and str(q.get("q") or "").strip()):
                errors.append(f"step {i}: a quiz question needs `q:` (the question)")
            elif isinstance(q, str) or not str(q.get("answer") or "").strip():
                warnings.append(f"step {i}: a quiz question has no `answer:`; the grader will have no model answer")
            if isinstance(q, dict) and "always" in q and not isinstance(q["always"], bool):
                errors.append(f"step {i}: a quiz question's `always:` must be true or false")
            if isinstance(q, dict) and q.get("rubric") is not None and not isinstance(q["rubric"], (str, dict)):
                errors.append(f"step {i}: a quiz question's `rubric:` is text, or what each grade needs "
                              "({2: ..., 1: ...})")
            parts = textutil.question_parts(str(q.get("q") or "") if isinstance(q, dict) else str(q))
            if parts >= 3:
                warnings.append(f"step {i}: a quiz question asks {parts} things at once; students lose points on "
                                "the part they miss. Ask one or two, and say what a full answer needs")
        if st.get("resume") is not None and not isinstance(st["resume"], str):
            errors.append(f"step {i}: `resume:` is text (Markdown): how to bring the environment back")
        if st.get("solution") is not None:
            problems = solution_problems(st["solution"])
            errors.extend(f"step {i}: {p}" for p in problems)
            if not problems and st["solution"].get("checked") is True and not pacing.solution_passes(st):
                warnings.append(f"step {i}: the guided solution is marked checked, but its output no longer "
                                "passes the step's expect_output checks")
        if textutil.has_hebrew(st.get("text", "")):
            bare = _bare_identifiers(st["text"])
            if bare:
                warnings.append(f"step {i}: put code names in backticks so the chat lays out the Hebrew "
                                f"right-to-left: {', '.join(sorted(bare)[:5])}")
    from backend import plans  # plans imports pacing and exercises; avoids a cycle at import
    errors.extend(plans.deps_problems(ex))
    # A Codespace is the same Linux for everyone: no Windows/macOS differences.
    lint = [] if ex.get("workspace") == "codespace" else portability.lint_exercise(
        ex, set(terminal.policy_for(ex)["allow"]))
    for w in lint:
        (errors if w["level"] == "error" else warnings).append(
            f"step {w['step']}: `{w['line']}` — {w['message']}")
    if ex.get("check_command") and not str(ex["check_command"]).split()[0] in ("python", "python3", "py"):
        errors.append("check_command must run python (e.g. 'python checks.py'): the plugin runs nothing else")

    words = len(str(ex.get("brief_md") or "").split())
    if words > BRIEF_WORDS:
        warnings.append(f"the opening message (brief_md) has {words} words; students said that long texts hide "
                        f"what matters. About {BRIEF_WORDS} at most, with one line per command")

    faq = ex.get("faq") or []
    files = sorted(p.name for p in (path / FILES_DIR).iterdir()) if (path / FILES_DIR).is_dir() else []
    for f in files:
        if f.endswith(".csv") and _hebrew_in_csv(path / FILES_DIR / f):
            warnings.append(f"files/{f} has Hebrew values: tables printed in PyCharm's console show "
                            "Hebrew rows out of order (seen in class); consider Latin spellings")
    if "checks.py" in files and not ex.get("check_command"):
        warnings.append("files/checks.py exists but no check_command: add `check_command: python checks.py` "
                        "to attach its output to every step submission")
    if ex.get("pacing") == "class":
        if not any(s.get("expect_output") for s in steps):
            warnings.append("pacing: class, but no step has expect_output: students finish steps "
                            "without pasting any output")
        if not ex.get("open_steps"):
            warnings.append("open_steps is 0: students see nothing until the teacher opens step 1")
    if steps and len(faq) < BANK_TARGET:
        warnings.append(f"the question bank has {len(faq)} question(s) (faq.yaml); about {BANK_TARGET} "
                        "cover most of what students ask")
    minutes = sum(float(s.get("minutes") or 0) for s in steps)
    summary = {
        "folder": str(path),
        "exercise_id": ex["exercise_id"],
        "title_en": ex.get("title_en"),
        "title_he": ex.get("title_he"),
        "course_name": ex.get("course_name"),
        "steps": len(steps),
        "minutes": minutes or None,
        "teacher_answers": sum(1 for s in steps if str(s.get("expected") or "").strip()),
        "bank_questions": len(faq),
        "files": files,
        "download": ex.get("download_name"),
        "variants": 0 if ex.get("implicit_variant") else len(ex["variants"]),
        "check_command": ex.get("check_command"),
        "pacing": ex.get("pacing"),
        "open_steps": ex.get("open_steps"),
        "checked_steps": sum(1 for s in steps if s.get("expect_output")),
        "quiz_questions": sum(len(s.get("quiz") or []) for s in steps),
        "solutions": sum(1 for s in steps if isinstance(s.get("solution"), dict)),
        "solutions_checked": sum(1 for s in steps if isinstance(s.get("solution"), dict)
                                 and s["solution"].get("checked") is True),
    }
    return {"ok": not errors, "errors": errors, "warnings": warnings, "summary": summary}


def solution_problems(sol: Any) -> list[str]:
    """What is wrong with a step's guided solution (SOLUTION_KEYS), as
    readable lines; empty when it is fine."""
    if not isinstance(sol, dict):
        return ["the guided solution (`solution:`) must be a mapping"]
    out = []
    unknown = set(sol) - set(SOLUTION_KEYS)
    if unknown:
        out.append(f"the guided solution has unknown key(s) {', '.join(sorted(map(str, unknown)))} "
                   f"(use {', '.join(SOLUTION_KEYS)})")
    if sol.get("source") not in SOLUTION_SOURCES:
        out.append("the guided solution's `source:` must be document or model")
    if "checked" in sol and not isinstance(sol["checked"], bool):
        out.append("the guided solution's `checked:` must be true or false")
    path = sol.get("path")
    if not isinstance(path, list) or not path:
        out.append("the guided solution needs `path:`, a list of actions (each with `do:`)")
    else:
        for n, item in enumerate(path, 1):
            if not isinstance(item, dict) or not str(item.get("do") or "").strip():
                out.append(f"action {n} of the guided solution needs `do:` (what to do)")
                continue
            extra = set(item) - set(SOLUTION_PATH_KEYS)
            if extra:
                out.append(f"action {n} of the guided solution has unknown key(s) "
                           f"{', '.join(sorted(map(str, extra)))} (use {', '.join(SOLUTION_PATH_KEYS)})")
            if any(item.get(k) is not None and not isinstance(item.get(k), str) for k in SOLUTION_PATH_KEYS):
                out.append(f"action {n} of the guided solution: do, code, why and output are text")
    mistakes = sol.get("mistakes")
    if mistakes is not None and (not isinstance(mistakes, list) or not all(isinstance(m, str) for m in mistakes)):
        out.append("the guided solution's `mistakes:` must be a list of sentences")
    if sol.get("say_in_class") is not None and not isinstance(sol["say_in_class"], str):
        out.append("the guided solution's `say_in_class:` is text")
    return out


def _bare_identifiers(text: str) -> set[str]:
    out = set()
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not textutil.has_hebrew(line):
            continue
        out |= set(_BARE_IDENT.findall(_INLINE_CODE.sub(" ", line)))
    return out


def _hebrew_in_csv(path: Path, sample: int = 20_000) -> bool:
    try:
        with path.open(encoding="utf-8", errors="ignore") as f:
            return textutil.has_hebrew(f.read(sample))
    except OSError:
        return False


# --- installing -------------------------------------------------------------------

def install_folder(src: Path, replace: bool = True) -> dict[str, Any]:
    """Validate a package folder and copy it into exercises/<exercise_id>
    (nothing to copy when it is already there). The previous version goes to
    exercises/.previous/. Returns the validation result plus `installed_to`."""
    src = Path(src).expanduser().resolve()
    result = validate_package(src)
    if not result["ok"]:
        return result
    target = exercises_dir() / result["summary"]["exercise_id"]
    if src == target.resolve():
        result["installed_to"] = str(target)
        return result
    if target.exists() and not replace:
        result.update(ok=False, errors=[f"an exercise '{target.name}' is already installed"])
        return result
    exercises_dir().mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=exercises_dir()))
    try:
        shutil.copytree(src, staging, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".DS_Store", "*.pyc"))
        if target.exists():
            keep = stamped(exercises_dir() / ".previous", target.name)
            keep.parent.mkdir(parents=True, exist_ok=True)
            target.rename(keep)
        staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    result["installed_to"] = str(target)
    return result


# --- downloads ---------------------------------------------------------------------

_ZIP_CACHE: dict[str, tuple[float, bytes]] = {}


def download_zip(ex: dict[str, Any]) -> Optional[bytes]:
    """The package's files/ as one zip (cached until a file changes)."""
    if not ex.get("files_dir"):  # (Path("") would be the server's own folder)
        return None
    files = Path(ex["files_dir"])
    if not files.is_dir():
        return None
    entries = sorted(p for p in files.rglob("*") if p.is_file() and p.name != ".DS_Store")
    stamp = max((p.stat().st_mtime for p in entries), default=0.0)
    cached = _ZIP_CACHE.get(str(files))
    if cached and cached[0] == stamp:
        return cached[1]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in entries:
            z.write(p, p.relative_to(files).as_posix())
    data = buf.getvalue()
    _ZIP_CACHE[str(files)] = (stamp, data)
    return data


# --- dashboard edits ---------------------------------------------------------------

# exercise.yaml keys the dashboard's edit form may change.
_EDITABLE = ("title_en", "title_he", "default_mode", "brief_md", "welcome_suggestions",
             "required_error_strings", "param_labels", "tutor_notes", "terminal", "language",
             "course_name", "check_command", "scaffold_filename", "chat_history", "resume_minutes",
             "output_in_chat", "answer_in_chat", "quiz_review", "exam")
_STEP_KEYS = ("title", "text", "minutes")
# Switches that are off unless exercise.yaml says otherwise: an edit that leaves
# one off doesn't add it to a file that never had it.
_OFF_BY_DEFAULT = ("exam",)


def _rt_yaml():
    from ruamel.yaml import YAML  # round-trip: keeps the lecturer's comments and layout
    rt = YAML()
    rt.preserve_quotes = True
    # Never fold a long line: a fold at a run of two spaces (as in an expected
    # output or a bank answer, "[-0.138  0.037 ...]") comes back as one space.
    rt.width = 1_000_000
    rt.indent(mapping=2, sequence=4, offset=2)
    return rt


def _scalar(value: Any) -> Any:
    """Multi-line text as a YAML block (|), like the files the skill writes."""
    from ruamel.yaml.scalarstring import LiteralScalarString
    if isinstance(value, str) and "\n" in value:
        return LiteralScalarString(value if value.endswith("\n") else value + "\n")
    return value


def write_back(current: dict[str, Any], payload: dict[str, Any]) -> None:
    """Write a dashboard edit into the package's exercise.yaml and teacher.yaml.
    Only the keys the payload carries change; the previous files are kept in
    exercises/.previous/."""
    folder = Path(current["package_dir"])
    rt = _rt_yaml()
    ex_path, t_path = folder / EXERCISE_FILE, folder / TEACHER_FILE
    doc = rt.load(ex_path.read_text(encoding="utf-8"))
    teacher = rt.load(t_path.read_text(encoding="utf-8")) if t_path.is_file() else None
    if teacher is None:
        from ruamel.yaml.comments import CommentedMap
        teacher = CommentedMap()

    for key in _EDITABLE:
        if key in payload and payload[key] is not None:
            if payload[key] in ("", []) and key not in doc:
                continue
            if key in _OFF_BY_DEFAULT and payload[key] is False and key not in doc:
                continue  # leave the default unwritten
            doc[key] = _scalar(payload[key])
    variants = payload.get("variants")
    if variants is not None and not (current.get("implicit_variant") and variants == current["variants"]):
        doc["variants"] = variants

    steps = payload.get("steps")
    if steps is not None:
        old = doc.get("steps") or []
        new_steps = []
        # teacher.yaml's steps as a list in step order (it may be a mapping by step number).
        t_old = _teacher_list(teacher.get("steps"), len(old))
        t_new = []
        used: set[int] = set()
        for i, st in enumerate(steps):
            # The step this one was in the files (the editor moves, adds and
            # removes steps): its other keys, and every teacher-only key the
            # editor doesn't show (quiz, evidence, the guided solution), move with it.
            src = _source_index(st, i, len(old))
            item = old[src] if src is not None else {}
            t_item = t_old[src] if src is not None and src < len(t_old) and t_old[src] else {}
            if src is not None and src in used:  # the same step twice: the second is a copy
                item, t_item = copy.deepcopy(item), copy.deepcopy(t_item)
            if src is not None:
                used.add(src)
            for k in _STEP_KEYS:
                if st.get(k) not in (None, ""):
                    item[k] = _scalar(st[k])
                elif k == "minutes" and k in item and st.get(k) is None:
                    del item[k]
            for k in TEACHER_STEP_KEYS:
                item.pop(k, None)  # teacher-only: never in exercise.yaml
            new_steps.append(item)
            if "expected" in st:
                t_item["expected"] = _scalar(st.get("expected") or "")
            for k in ("questions", "evidence", "os_check"):
                if st.get(k) not in (None, "", []):
                    t_item[k] = st[k]
            # None: the editor didn't send it (keep); empty: removed in the editor.
            if st.get("expected_output") is not None:
                if st["expected_output"].strip():
                    t_item["expected_output"] = _scalar(st["expected_output"])
                else:
                    t_item.pop("expected_output", None)
            if st.get("expect_output") is not None:
                rules = [{k: v for k, v in r.items() if v} for r in st["expect_output"] if r.get("match")]
                if rules:
                    t_item["expect_output"] = rules
                else:
                    t_item.pop("expect_output", None)
            # The guided solution only when the payload carries one (a duplicate);
            # otherwise the one in the files stays as it is.
            if st.get("solution") is not None:
                t_item["solution"] = _block_text(st["solution"])
            t_new.append(t_item)
        doc["steps"] = new_steps
        teacher["steps"] = t_new

    keep = stamped(exercises_dir() / ".previous", folder.name)
    keep.mkdir(parents=True, exist_ok=True)
    for p in (ex_path, t_path):
        if p.is_file():
            shutil.copy2(p, keep / p.name)
    with ex_path.open("w", encoding="utf-8") as f:
        rt.dump(doc, f)
    if teacher:
        with t_path.open("w", encoding="utf-8") as f:
            rt.dump(teacher, f)


def write_step_keys(current: dict[str, Any], n: int, updates: dict[str, Any]) -> None:
    """Write teacher-only keys of step n into the package's teacher.yaml (a value of None
    removes the key). The previous file is kept in exercises/.previous/."""
    folder = Path(current["package_dir"])
    rt = _rt_yaml()
    t_path = folder / TEACHER_FILE
    teacher = rt.load(t_path.read_text(encoding="utf-8")) if t_path.is_file() else None
    if teacher is None:
        from ruamel.yaml.comments import CommentedMap
        teacher = CommentedMap()
    count = len(current.get("steps") or [])
    t_steps = _teacher_list(teacher.get("steps"), count)
    t_steps = list(t_steps) + [None] * (count - len(t_steps))
    item = t_steps[n - 1] or {}
    for k, v in updates.items():
        if k not in TEACHER_STEP_KEYS:
            raise ValueError(f"not a teacher key: {k}")
        if v is None:
            item.pop(k, None)
        else:
            item[k] = v
    t_steps[n - 1] = item
    teacher["steps"] = [s or {} for s in t_steps]
    keep = stamped(exercises_dir() / ".previous", folder.name)
    keep.mkdir(parents=True, exist_ok=True)
    if t_path.is_file():
        shutil.copy2(t_path, keep / t_path.name)
    with t_path.open("w", encoding="utf-8") as f:
        rt.dump(teacher, f)


def _source_index(step: dict[str, Any], i: int, count: int) -> Optional[int]:
    """The index (0-based) in the files of the step the editor sent at
    position i: its `from_step` (1-based; 0 = a new step), or, from an editor
    that doesn't send it, the step at the same position."""
    n = step.get("from_step")
    if n is None:
        return i if i < count else None
    return n - 1 if isinstance(n, int) and 1 <= n <= count else None


def _teacher_list(raw: Any, count: int) -> list:
    """teacher.yaml `steps` as a list in step order."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        return [raw.get(n, raw.get(str(n))) for n in range(1, count + 1)]
    return []


def _block_text(value: Any) -> Any:
    """A nested value with its multi-line strings as YAML blocks (|)."""
    if isinstance(value, dict):
        return {k: _block_text(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_block_text(v) for v in value]
    return _scalar(value)


# faq.yaml keys, in the order the skill writes them.
_FAQ_KEYS = ("id", "step", "question", "paraphrases", "answers", "approved", "source", "model")


def write_faq(current: dict[str, Any], entries: list[dict[str, Any]]) -> Path:
    """Write the question bank into the package's faq.yaml (the previous file is
    kept in exercises/.previous/). Returns the file's path. The file is
    written whole from `entries` (comments in it are not kept), into a
    temporary file next to it that then replaces it: a write that fails half
    way leaves the old faq.yaml as it was, never an empty or partial one
    (which would keep the whole package from loading)."""
    folder = Path(current["package_dir"])
    path = folder / FAQ_FILE
    questions = []
    for e in entries:
        item = {}
        for k in _FAQ_KEYS:
            v = e.get(k)
            if k in ("step", "source", "model") and v is None:
                continue
            if k == "paraphrases" and not v:
                continue
            if k == "approved" and v is True:
                continue
            if k == "answers":
                v = {lvl: {lang: _scalar(t) for lang, t in texts.items()} for lvl, texts in v.items()}
            item[k] = v
        questions.append(item)
    if path.is_file():
        keep = stamped(exercises_dir() / ".previous", folder.name)
        keep.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, keep / path.name)
    rt = _rt_yaml()
    tmp = folder / f".{FAQ_FILE}.{uuid.uuid4().hex}.tmp"
    try:
        with tmp.open("x", encoding="utf-8") as f:
            rt.dump({"questions": questions}, f)
            f.flush()
            os.fsync(f.fileno())
        if path.is_file():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


_RUNTIME_KEYS = {"source", "edited", "package_dir", "files_dir", "download_name", "implicit_variant",
                 "os_warnings", "faq", "teacher_notes"}


def split_teacher_fields(ex: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(exercise.yaml body, teacher.yaml body) of an exercise dict."""
    student = {k: v for k, v in ex.items() if k not in _RUNTIME_KEYS and v not in (None, [], "")}
    if ex.get("implicit_variant"):
        student.pop("variants", None)
    t_steps, s_steps = [], []
    for st in ex.get("steps") or []:
        s_steps.append({k: v for k, v in st.items() if k not in TEACHER_STEP_KEYS})
        t_steps.append({k: st[k] for k in TEACHER_STEP_KEYS if st.get(k) not in (None, "", [])})
    if s_steps:
        student["steps"] = s_steps
    teacher: dict[str, Any] = {}
    if ex.get("teacher_notes"):
        teacher["notes"] = ex["teacher_notes"]
    if any(t_steps):
        teacher["steps"] = t_steps
    return student, teacher

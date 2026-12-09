import datetime
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

import yaml

from backend import db, packages, portability, terminal

logger = logging.getLogger(__name__)

_LOADED: dict[str, dict[str, Any]] = {}
# The ids that came from a bundled YAML file. A DB row with one of these ids is
# an *edit* of a built-in (it overrides the YAML in memory) rather than a
# console-authored exercise.
_YAML_IDS: set[str] = set()
# The ids that came from a package folder (backend/packages.py). The folder is
# the source of truth: edits are written back into it, never into the DB.
_PACKAGE_IDS: set[str] = set()
# Packages that failed to load at the last (re)load: [{folder, error}].
_LOAD_ERRORS: list[dict[str, str]] = []

_ACTIVE_SETTING_KEY = "active_exercise_id"
# Stored in place of an id when the teacher switched the active exercise off:
# students outside every course then get no exercise.
_DISABLED = "__none__"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Optional exercise fields kept in the DB row's `data` JSON, and kept on an edit
# that doesn't send them (the dashboard form has no input for some).
_EXTRA_KEYS = ("scaffold_filename", "course_name", "language", "tutor_notes", "steps", "terminal",
               "check_command", "faq", "pacing", "open_steps", "workspace",
               "chat_history", "resume_minutes", "output_in_chat", "answer_in_chat", "quiz_review",
               "exam")


_DIRECTORY: Optional[Path] = None


def load_all(directory: Path) -> dict[str, dict[str, Any]]:
    """Load the bundled YAML exercises, then the packages in the private data
    folder (a package wins over a bundled exercise with the same id). Clears the
    cache first, so this is the canonical 'start from disk' step. Call
    load_from_db() afterwards to layer dashboard-made exercises on top."""
    global _DIRECTORY
    _DIRECTORY = directory
    _LOADED.clear()
    _YAML_IDS.clear()
    _PACKAGE_IDS.clear()
    _LOAD_ERRORS.clear()
    for path in sorted(directory.glob("*.yaml")):
        with path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
        _validate(data, str(path))
        data["source"] = "yaml"
        data["edited"] = False
        data.setdefault("param_labels", [])
        data.setdefault("scaffold_filename", None)
        _check_os(data)
        _LOADED[data["exercise_id"]] = data
        _YAML_IDS.add(data["exercise_id"])
    for folder in packages.package_dirs():
        _load_package(folder)
    return _LOADED


def _load_package(folder: Path) -> Optional[dict[str, Any]]:
    """Load one package folder into the cache; a broken one is logged and kept
    out (see load_errors()) rather than stopping the server."""
    try:
        data = packages.load_package(folder)
        _validate(data, folder.name)
    except ValueError as e:
        logger.warning("exercise package skipped: %s", e)
        _LOAD_ERRORS.append({"folder": str(folder), "error": str(e)})
        return None
    eid = data["exercise_id"]
    if eid in _YAML_IDS:
        logger.warning("package %s replaces the bundled exercise with the same id", folder)
        _YAML_IDS.discard(eid)
    _check_os(data)
    _LOADED[eid] = data
    _PACKAGE_IDS.add(eid)
    return data


def reload_package(exercise_id: str) -> dict[str, Any]:
    """Load one package again from its folder (after an edit or an install)."""
    folder = packages.exercises_dir() / exercise_id
    if exercise_id in _PACKAGE_IDS and _LOADED.get(exercise_id, {}).get("package_dir"):
        folder = Path(_LOADED[exercise_id]["package_dir"])
    _LOAD_ERRORS[:] = [e for e in _LOAD_ERRORS if Path(e["folder"]) != folder]
    data = _load_package(folder)
    if data is None:
        raise ValueError(_LOAD_ERRORS[-1]["error"])
    return data


def load_errors() -> list[dict[str, str]]:
    return list(_LOAD_ERRORS)


def is_package(exercise_id: str) -> bool:
    return exercise_id in _PACKAGE_IDS


def reload_all() -> dict[str, dict[str, Any]]:
    """Start again from disk, then layer the database's edits on top (what the
    server does at startup)."""
    if _DIRECTORY is None:
        raise RuntimeError("load_all() was never called")
    load_all(_DIRECTORY)
    load_from_db()
    return _LOADED


def load_from_db() -> None:
    """Layer DB-stored exercises over the YAML. The DB wins on an id collision:
    a row whose id matches a YAML file is a teacher *edit* of that built-in and
    overrides it (marked edited=True); any other row is a console-authored
    exercise."""
    with db.conn() as c:
        rows = c.execute(
            "SELECT exercise_id, title_en, title_he, default_mode, brief_md, data "
            "FROM exercises"
        ).fetchall()
        banks = c.execute("SELECT exercise_id, faq FROM exercise_faq").fetchall()
    for row in rows:
        if row["exercise_id"] in _PACKAGE_IDS:
            logger.warning("ignoring the database copy of %s: its package folder is the source",
                           row["exercise_id"])
            continue
        ex = _row_to_exercise(row)
        _check_os(ex)
        _LOADED[row["exercise_id"]] = ex
    # The question bank saved for a bundled exercise nobody edited (set_faq):
    # everything else still comes from its YAML file.
    for row in banks:
        ex = _LOADED.get(row["exercise_id"])
        if ex is not None and row["exercise_id"] in _YAML_IDS and not ex.get("edited"):
            ex["faq"] = json.loads(row["faq"])


def _row_to_exercise(row: Any) -> dict[str, Any]:
    extra = json.loads(row["data"])
    is_yaml = row["exercise_id"] in _YAML_IDS
    return {
        "exercise_id": row["exercise_id"],
        "title_en": row["title_en"],
        "title_he": row["title_he"],
        "default_mode": row["default_mode"],
        "brief_md": row["brief_md"],
        "variants": extra.get("variants", []),
        "welcome_suggestions": extra.get("welcome_suggestions", []),
        "required_error_strings": extra.get("required_error_strings", []),
        "param_labels": extra.get("param_labels", []),
        **{k: extra.get(k) for k in _EXTRA_KEYS},
        # An edit of a built-in keeps the 'yaml' source but is flagged edited so
        # the dashboard can show "built-in (edited)".
        "source": "yaml" if is_yaml else "console",
        "edited": is_yaml,
    }


def _check_os(ex: dict[str, Any]) -> None:
    """Attach the Windows/macOS differences of the exercise's terminal commands
    (backend/portability.py) as ex["os_warnings"], and log the ones that break.
    Not for an exercise done in a GitHub Codespace: every student has the same Linux."""
    if ex.get("workspace") == "codespace":
        ex["os_warnings"] = []
        return
    allow = set(terminal.policy_for(ex)["allow"])
    ex["os_warnings"] = portability.lint_exercise(ex, allow)
    for w in ex["os_warnings"]:
        if w["level"] == "error":
            logger.warning("%s step %s: %s — %s", ex["exercise_id"], w["step"], w["line"], w["message"])


def get(exercise_id: str) -> dict[str, Any]:
    return _LOADED[exercise_id]


def active() -> Optional[dict[str, Any]]:
    """The exercise students outside every course get assigned to. Honors the
    teacher's choice stored in system_settings; None when the teacher switched it
    off. Falls back to the first exercise alphabetically (the original
    single-exercise MVP behavior) when unset or stale."""
    if not _LOADED:
        raise RuntimeError("No exercises loaded")
    chosen = _get_setting(_ACTIVE_SETTING_KEY)
    if chosen == _DISABLED:
        return None
    if chosen and chosen in _LOADED:
        return _LOADED[chosen]
    return first()


def first() -> dict[str, Any]:
    """The first exercise alphabetically, for callers that always need one."""
    return next(iter(_LOADED.values()))


def active_id() -> Optional[str]:
    ex = active()
    return ex["exercise_id"] if ex else None


def all() -> list[dict[str, Any]]:
    """Every loaded exercise, for the teacher dashboard list."""
    return list(_LOADED.values())


def variants(exercise_id: str) -> list[dict[str, Any]]:
    return _LOADED[exercise_id]["variants"]


def variant(exercise_id: str, variant_id: str) -> dict[str, Any]:
    for v in variants(exercise_id):
        if v["id"] == variant_id:
            return v
    # An exercise without variants has one implicit variant; sessions started
    # when it still had a placeholder one ("A", "v1") open that.
    if _LOADED[exercise_id].get("implicit_variant"):
        return variants(exercise_id)[0]
    raise KeyError(f"variant {variant_id} not found in {exercise_id}")


def create(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist a NEW teacher-authored exercise, then add it to
    _LOADED live (no restart). Raises ValueError on a semantic problem,
    DuplicateExercise if the id already exists (built-in or console)."""
    _validate(payload, "console")
    exercise_id = payload["exercise_id"]
    if exercise_id in _LOADED:
        raise DuplicateExercise(exercise_id)
    if payload.get("steps"):
        payload = {**payload, "steps": [{k: v for k, v in st.items() if k != "from_step"}
                                        for st in payload["steps"]]}
    return _upsert(payload)


def update(exercise_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Overwrite an existing exercise — built-in OR console. Editing a built-in
    writes a DB row that shadows its YAML (flagged edited=True). The id can't be
    changed here (that's what 'duplicate' is for). Raises KeyError if unknown."""
    if exercise_id not in _LOADED:
        raise KeyError(exercise_id)
    payload = {**payload, "exercise_id": exercise_id}
    if exercise_id in _PACKAGE_IDS:
        # A package: write the edit into its files and load it again.
        current = _LOADED[exercise_id]
        merged = {**current, **{k: v for k, v in payload.items() if v is not None}}
        if current.get("implicit_variant") and payload.get("variants") == current["variants"]:
            merged["implicit_variant"] = True
        _validate(merged, "update")
        packages.write_back(current, payload)
        return reload_package(exercise_id)
    # Preserve fields the editor UI may not send. The dashboard form has no
    # scaffold_filename input, so a plain edit would otherwise wipe it (and with
    # it the exercise's language) — keep the current value when none is given.
    for key in _EXTRA_KEYS:
        if isinstance(payload.get(key), bool):
            continue  # a switch the form sent (exam, chat_history): false is a choice too
        if not payload.get(key):
            existing = _LOADED.get(exercise_id, {}).get(key)
            if existing:
                payload[key] = existing
    # The edit form sends step text and the expected answer; keep the rest
    # (os_check, evidence, quiz, the guided solution, …) of each step it
    # doesn't mention, from where the step was before the edit (from_step).
    old_steps = _LOADED[exercise_id].get("steps") or []
    if payload.get("steps"):
        merged = []
        for i, st in enumerate(payload["steps"]):
            src = packages._source_index(st, i, len(old_steps))
            before = dict(old_steps[src]) if src is not None else {}
            merged.append({**before, **{k: v for k, v in st.items() if v is not None and k != "from_step"}})
        payload["steps"] = merged
    _validate(payload, "update")
    return _upsert(payload)


def _upsert(payload: dict[str, Any]) -> dict[str, Any]:
    """Write the exercise to the DB (insert or replace) and refresh _LOADED.
    Shared by create() and update(); the caller is responsible for the
    exists/not-exists policy."""
    exercise_id = payload["exercise_id"]
    is_yaml = exercise_id in _YAML_IDS
    data = {
        "variants": payload["variants"],
        "welcome_suggestions": payload.get("welcome_suggestions", []),
        "required_error_strings": payload.get("required_error_strings", []),
        "param_labels": payload.get("param_labels", []),
        **{k: payload.get(k) for k in _EXTRA_KEYS},
    }
    with db.conn() as c:
        c.execute(
            "INSERT INTO exercises "
            "(exercise_id, title_en, title_he, default_mode, brief_md, data, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(exercise_id) DO UPDATE SET "
            "  title_en = excluded.title_en, title_he = excluded.title_he, "
            "  default_mode = excluded.default_mode, brief_md = excluded.brief_md, "
            "  data = excluded.data, updated_at = CURRENT_TIMESTAMP",
            (
                exercise_id,
                payload["title_en"],
                payload.get("title_he"),
                payload["default_mode"],
                payload["brief_md"],
                json.dumps(data),
                "yaml" if is_yaml else "console",
            ),
        )

    stored = {
        "exercise_id": exercise_id,
        "title_en": payload["title_en"],
        "title_he": payload.get("title_he"),
        "default_mode": payload["default_mode"],
        "brief_md": payload["brief_md"],
        "variants": payload["variants"],
        "welcome_suggestions": data["welcome_suggestions"],
        "required_error_strings": data["required_error_strings"],
        "param_labels": data["param_labels"],
        **{k: data[k] for k in _EXTRA_KEYS},
        "source": "yaml" if is_yaml else "console",
        "edited": is_yaml,
    }
    _check_os(stored)
    _LOADED[exercise_id] = stored
    return stored


def set_step_keys(exercise_id: str, n: int, updates: dict[str, Any]) -> dict[str, Any]:
    """Change teacher-only keys of step n (backend/plans.py: needs, if_removed, points;
    None removes one). Checked first; a package's teacher.yaml is written and the package
    loaded again. Raises KeyError (no such exercise) or ValueError (a problem)."""
    import copy
    from backend import plans  # plans imports exercises; avoids a cycle at import
    if exercise_id not in _LOADED:
        raise KeyError(exercise_id)
    ex = _LOADED[exercise_id]
    total = len(ex.get("steps") or [])
    if not 1 <= n <= total:
        raise ValueError(f"No step {n} (the exercise has {total})")
    if exercise_id not in _PACKAGE_IDS:
        raise ValueError("Only an exercise installed as a package keeps its steps' dependencies")
    trial = copy.deepcopy(ex)
    for k, v in updates.items():
        if v is None:
            trial["steps"][n - 1].pop(k, None)
        else:
            trial["steps"][n - 1][k] = v
    problems = plans.deps_problems(trial)
    if problems:
        raise ValueError("; ".join(problems))
    packages.write_step_keys(ex, n, updates)
    return reload_package(exercise_id)


def set_faq(exercise_id: str, entries: list[dict[str, Any]]) -> None:
    """Replace an exercise's question bank (backend/bank.py entries) and persist
    it: a package's faq.yaml (its folder is the source of truth); for a
    bundled exercise the lecturer never edited, the bank alone (table
    exercise_faq), so its YAML file stays the source of the rest and a later
    change to the file still counts; else the exercise's database row. Raises
    KeyError for an unknown exercise."""
    ex = _LOADED[exercise_id]
    if exercise_id in _PACKAGE_IDS:
        packages.write_faq(ex, entries)
        ex["faq"] = entries
        return
    if exercise_id in _YAML_IDS and not ex.get("edited"):
        with db.conn() as c:
            c.execute(
                "INSERT INTO exercise_faq (exercise_id, faq) VALUES (?, ?) "
                "ON CONFLICT(exercise_id) DO UPDATE SET faq = excluded.faq, updated_at = CURRENT_TIMESTAMP",
                (exercise_id, json.dumps(entries, ensure_ascii=False)))
        ex["faq"] = entries
        return
    _upsert({**ex, "faq": entries})


# --- dates: when an exercise came to this server, and when it last changed ----------


def _iso(ts: Optional[float]) -> Optional[str]:
    """A file time as UTC ISO 8601 ("2026-11-12T09:06:36Z")."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _db_iso(value: Optional[str]) -> Optional[str]:
    """A database time (UTC, "2026-11-12 09:06:36") in the same form."""
    return f"{value.replace(' ', 'T')}Z" if value else None


def _born(path: Path) -> Optional[float]:
    """When the file or folder was created, where the system keeps it (macOS,
    Windows); None elsewhere (Linux)."""
    try:
        return getattr(path.stat(), "st_birthtime", None)
    except OSError:
        return None


def _file_times(root: Path) -> tuple[Optional[float], Optional[float]]:
    """(oldest, newest) modification time of the files under root, hidden ones
    (.previous/, .DS_Store) left out."""
    times = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if not name.startswith("."):
                try:
                    times.append(os.stat(os.path.join(folder, name)).st_mtime)
                except OSError:
                    pass
    return (min(times), max(times)) if times else (None, None)


def dates() -> dict[str, dict[str, Optional[str]]]:
    """Every loaded exercise's {added_at, changed_at} (UTC ISO 8601, or None),
    for the dashboard's sorting and date filter. A package: added = when its
    folder was made (installed; its oldest file where the system doesn't keep
    that), changed = its newest file. One made in the dashboard: its database
    row's times. A bundled sample: no date of its own (its file time is only
    when REINS Edu was installed or updated); changed = the lecturer's last
    edit of it, or of its question bank, if any."""
    with db.conn() as c:
        rows = {r["exercise_id"]: r for r in c.execute(
            "SELECT exercise_id, created_at, updated_at FROM exercises")}
        banks = {r["exercise_id"]: r["updated_at"] for r in c.execute(
            "SELECT exercise_id, updated_at FROM exercise_faq")}
    out = {}
    for eid, ex in _LOADED.items():
        added = changed = None
        row = rows.get(eid)
        if eid in _PACKAGE_IDS and ex.get("package_dir"):
            folder = Path(ex["package_dir"])
            oldest, newest = _file_times(folder)
            added, changed = _iso(_born(folder) or oldest), _iso(newest)
            if added and changed and added > changed:
                added = changed  # a folder copied (or synced) after its files were written
        elif eid in _YAML_IDS:
            edit = (row["updated_at"] or row["created_at"]) if row and ex.get("edited") else banks.get(eid)
            changed = _db_iso(edit)
        elif row:
            added, changed = _db_iso(row["created_at"]), _db_iso(row["updated_at"] or row["created_at"])
        out[eid] = {"added_at": added, "changed_at": changed or added}
    return out


def set_active(exercise_id: Optional[str]) -> None:
    """Make an exercise the active one; None switches the active exercise off."""
    if exercise_id is None:
        _set_setting(_ACTIVE_SETTING_KEY, _DISABLED)
        return
    if exercise_id not in _LOADED:
        raise KeyError(exercise_id)
    _set_setting(_ACTIVE_SETTING_KEY, exercise_id)


class DuplicateExercise(Exception):
    """Raised when creating an exercise whose id already exists."""

    def __init__(self, exercise_id: str):
        super().__init__(f"exercise {exercise_id!r} already exists")
        self.exercise_id = exercise_id


def _get_setting(key: str) -> str | None:
    with db.conn() as c:
        row = c.execute(
            "SELECT value FROM system_settings WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else None


def _set_setting(key: str, value: str) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO system_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def validate(data: dict[str, Any], where: str) -> None:
    """Raise ValueError on any problem with an exercise dict (public name)."""
    _validate(data, where)


def _validate(data: dict[str, Any], where: str) -> None:
    """Single gate for both YAML and console-authored exercises. Raises
    ValueError on any problem (the route maps this to a 400)."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: exercise must be a mapping")
    required = ["exercise_id", "title_en", "default_mode", "brief_md", "variants"]
    for k in required:
        if k not in data or data[k] in (None, ""):
            raise ValueError(f"{where}: missing required key '{k}'")
    if not _ID_RE.match(str(data["exercise_id"])):
        raise ValueError(
            f"{where}: exercise_id must match {_ID_RE.pattern} "
            "(lowercase letters, digits, hyphens)"
        )
    if data["default_mode"] not in ("mentor", "coding_partner"):
        raise ValueError(f"{where}: default_mode must be mentor|coding_partner")
    if not isinstance(data["variants"], list) or not data["variants"]:
        raise ValueError(f"{where}: must define at least one variant")

    seen: set[str] = set()
    for i, v in enumerate(data["variants"]):
        if not isinstance(v, dict) or not v.get("id"):
            raise ValueError(f"{where}: variant #{i + 1} is missing an 'id'")
        vid = v["id"]
        if vid in seen:
            raise ValueError(f"{where}: duplicate variant id '{vid}'")
        seen.add(vid)

    # param_labels is optional; if given it must be a list of {key, ...} rows.
    labels = data.get("param_labels")
    if labels is not None:
        if not isinstance(labels, list):
            raise ValueError(f"{where}: param_labels must be a list")
        for i, pl in enumerate(labels):
            if not isinstance(pl, dict) or not pl.get("key"):
                raise ValueError(f"{where}: param_labels #{i + 1} is missing a 'key'")

    # scaffold_filename is optional; if given it selects the starter file (and,
    # via its extension, the language) the IDE plugin scaffolds for this exercise.
    terminal.validate(data.get("terminal"), where)

    pacing = data.get("pacing")
    if pacing is not None and pacing not in ("class", "pair"):
        raise ValueError(f"{where}: pacing must be 'class' (the teacher opens steps for everyone) "
                         "or 'pair' (the teacher approves each pair's step, the default)")
    if pacing == "class" and not data.get("steps"):
        raise ValueError(f"{where}: pacing: class needs steps")
    open_steps = data.get("open_steps")
    if open_steps is not None and (not isinstance(open_steps, int) or isinstance(open_steps, bool)
                                   or not 0 <= open_steps <= len(data.get("steps") or [])):
        raise ValueError(f"{where}: open_steps must be a number of steps, 0 to {len(data.get('steps') or [])}")
    workspace = data.get("workspace")
    if workspace is not None and workspace not in ("codespace", "ide"):
        raise ValueError(f"{where}: workspace must be 'codespace' or 'ide'")
    ch = data.get("chat_history")
    if ch is not None and not isinstance(ch, bool):
        raise ValueError(f"{where}: chat_history must be true or false")
    oic = data.get("output_in_chat")
    if oic is not None and oic not in ("confirm", "accept", "ask", "off"):
        raise ValueError(f"{where}: output_in_chat must be 'confirm', 'accept', 'ask' or 'off'")
    aic = data.get("answer_in_chat")
    if aic is not None and aic not in ("detect", "confirm", "answer"):
        raise ValueError(f"{where}: answer_in_chat must be 'detect', 'confirm' or 'answer'")
    qr = data.get("quiz_review")
    if qr is not None and qr not in ("zero", "partial", "off"):
        raise ValueError(f"{where}: quiz_review must be 'zero', 'partial' or 'off'")
    exam = data.get("exam")
    if exam is not None and not isinstance(exam, bool):
        raise ValueError(f"{where}: exam must be true or false")
    rm = data.get("resume_minutes")
    if rm is not None and (not isinstance(rm, int) or isinstance(rm, bool) or rm < 0):
        raise ValueError(f"{where}: resume_minutes must be a number of minutes (0 = always resume)")
    for i, st in enumerate(data.get("steps") or [], 1):
        for rule in (st.get("expect_output") or []) if isinstance(st, dict) else []:
            pattern = rule.get("match") if isinstance(rule, dict) else rule
            try:
                re.compile(str(pattern or ""))
            except re.error as e:
                raise ValueError(f"{where}: step {i}: output check {pattern!r} is broken ({e})")

    cc = data.get("check_command")
    if cc is not None and (not isinstance(cc, str) or not cc.strip()):
        raise ValueError(f"{where}: check_command must be a command line, e.g. 'python checks.py'")

    sf = data.get("scaffold_filename")
    if sf is not None:
        if not isinstance(sf, str) or not sf.strip() or "." not in sf:
            raise ValueError(f"{where}: scaffold_filename must be a filename with an extension")

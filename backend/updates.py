"""New versions of REINS Edu: is there one, and the dashboard's "Update now".

Each release on GitHub carries version.json: the version, short notes in English
and Hebrew, whether it is a security update, and the release file with its
SHA-256 fingerprint (.github/workflows/release.yml writes it). The server reads
the latest one at most once a day; that download is all it sends, and GitHub's
count of these downloads is the only usage number the authors see.
REINS_UPDATE_CHECK=off turns the check off, and REINS_UPDATE_URL points it
somewhere else (the CI's update test serves its own).

"Update now":
  1. refuses while a class is going on (a student wrote in the last
     ACTIVE_MINUTES minutes), unless the lecturer insists;
  2. backs up the database and the settings to data/backups/;
  3. downloads the release file and checks its fingerprint;
  4. unpacks it into data/updates/staging/ and checks it is the version expected;
  5. stops the server with exit code 75. The launcher (backend/launcher.py)
     swaps the files (backend/updater.py) and starts the new version; if that
     fails to start, it puts the previous version back.

A copy run from a git worktree (.git is a file there: a developer's setup) shows
the new version but is updated with git, not with the button.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tarfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from backend import datadir, names, settings, updater

RESTART_EXIT_CODE = 75
DEFAULT_URL = "https://github.com/Shpanier/reins-edu/releases/latest/download/version.json"
CHECK_EVERY = 24 * 3600
ACTIVE_MINUTES = 10
MAX_DOWNLOAD = 200 * 1024 * 1024
PREFIX = "reins-edu/"  # every path in the release file starts with it (git archive --prefix)

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

SERVER: Any = None  # the uvicorn.Server, set by backend/cli.py
_restart = False
_lock = threading.Lock()


class UpdateError(Exception):
    def __init__(self, reason: str, message: str, **extra: Any):
        super().__init__(message)
        self.reason, self.message, self.extra = reason, message, extra


def url() -> str:
    return names.env("UPDATE_URL") or DEFAULT_URL


def enabled() -> bool:
    return (names.env("UPDATE_CHECK") or "on").strip().lower() not in ("off", "0", "false", "no")


def managed_by_git() -> bool:
    return (datadir.APP_ROOT / ".git").is_file()


def parse_version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def _cache_file() -> Path:
    return datadir.updates_dir() / "check.json"


def _read_cache() -> dict[str, Any]:
    try:
        return json.loads(_cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_cache(data: dict[str, Any]) -> None:
    path = _cache_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _local(u: str) -> bool:
    return bool(re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?/", u))


def _notes(raw: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if isinstance(raw, dict):
        for lang in ("en", "he"):
            v = raw.get(lang)
            items = v if isinstance(v, list) else [v] if isinstance(v, str) else []
            out[lang] = [str(x)[:300] for x in items if str(x).strip()][:12]
    return out


def validate(info: Any) -> dict[str, Any]:
    """version.json as published, checked field by field."""
    if not isinstance(info, dict) or not _VERSION_RE.match(str(info.get("version", ""))):
        raise ValueError("version.json has no valid version")
    f = (info.get("files") or {}).get("tar.gz") or {}
    file_url, sha = str(f.get("url", "")), str(f.get("sha256", "")).lower()
    if not (file_url.startswith("https://") or _local(file_url)) or not _SHA_RE.match(sha):
        raise ValueError("version.json has no valid release file")
    return {"version": info["version"], "date": str(info.get("date", ""))[:10],
            "security": bool(info.get("security")), "notes": _notes(info.get("notes")),
            "file": {"url": file_url, "sha256": sha, "size": int(f.get("size") or 0)}}


def check(force: bool = False) -> dict[str, Any]:
    """The latest release's details, from GitHub at most once a day."""
    if not enabled():
        return {}
    cache = _read_cache()
    if not force and time.time() - float(cache.get("checked_at") or 0) < CHECK_EVERY:
        return cache
    try:
        r = httpx.get(url(), timeout=15, follow_redirects=True,
                      headers={"User-Agent": f"REINS-Edu/{settings.VERSION}"})
        r.raise_for_status()
        cache = {"checked_at": time.time(), "info": validate(r.json()), "error": None}
    except Exception as e:  # offline, GitHub down, no release yet: try again tomorrow
        cache = {"checked_at": time.time(), "info": cache.get("info"), "error": f"{type(e).__name__}: {e}"[:300]}
    _write_cache(cache)
    return cache


def available(info: Optional[dict[str, Any]]) -> bool:
    return bool(info) and parse_version(info["version"]) > parse_version(settings.VERSION)


def why_not() -> Optional[str]:
    """Why "Update now" can't run in this copy (None: it can)."""
    if managed_by_git():
        return "git"
    if os.environ.get("REINS_LAUNCHER") != "1" or SERVER is None:
        return "launcher"
    return None


def status() -> dict[str, Any]:
    cache = _read_cache() if enabled() else {}
    info = cache.get("info")
    last = updater.read_state() or {}
    return {
        "current": settings.VERSION,
        "enabled": enabled(),
        "checked_at": cache.get("checked_at"),
        "error": cache.get("error"),
        "latest": info,
        "available": available(info),
        "can_apply": why_not() is None,
        "why_not": why_not(),
        "busy": _lock.locked() or _restart,
        "last": {k: last.get(k) for k in ("state", "from", "to", "at", "error")} if last else None,
    }


def class_active(minutes: int = ACTIVE_MINUTES) -> int:
    """How many student messages were written in the last `minutes` minutes."""
    from backend import db

    with db.conn() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM messages WHERE role = 'user' "
                        "AND created_at >= datetime('now', ?)", (f"-{int(minutes)} minutes",)).fetchone()
    return int(row["n"])


def _backup(to_version: str) -> Path:
    from backend import db

    folder = datadir.backups_dir() / f"{datadir.stamp()}-before-{to_version}"
    folder.mkdir(parents=True, exist_ok=True)
    if Path(db.DB_PATH).is_file():
        datadir.backup_db(Path(db.DB_PATH), folder / Path(db.DB_PATH).name)
    env = settings.env_file()
    if env.is_file():
        shutil.copy2(env, folder / env.name)
        try:
            (folder / env.name).chmod(0o600)
        except OSError:
            pass
    return folder


def _download(file: dict[str, Any], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    n = 0
    with httpx.stream("GET", file["url"], timeout=60, follow_redirects=True,
                      headers={"User-Agent": f"REINS-Edu/{settings.VERSION}"}) as r:
        r.raise_for_status()
        with open(dest, "wb") as out:
            for chunk in r.iter_bytes(1 << 16):
                n += len(chunk)
                if n > MAX_DOWNLOAD:
                    raise UpdateError("download", "The release file is larger than expected.")
                h.update(chunk)
                out.write(chunk)
    if h.hexdigest() != file["sha256"]:
        dest.unlink(missing_ok=True)
        raise UpdateError("fingerprint", "The downloaded file doesn't match its fingerprint, "
                          "so it wasn't used. Try again later.")


def unpack(archive: Path, dest: Path) -> None:
    """The release file into dest, without the reins-edu/ prefix. Only plain
    files and folders inside dest; anything else stops the update."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    root = dest.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar:
            if m.issym() or m.islnk():
                continue  # links aren't needed to run REINS Edu
            name = m.name
            if not (m.isfile() or m.isdir()) or not (name + "/").startswith(PREFIX):
                raise UpdateError("archive", f"Unexpected entry in the release file: {name}")
            rel = name[len(PREFIX):].strip("/")
            if not rel:
                continue
            target = (dest / rel).resolve()
            if root not in target.parents and target != root:
                raise UpdateError("archive", f"Unsafe path in the release file: {name}")
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            assert src is not None
            with src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if m.mode & 0o111:
                target.chmod(0o755)


def apply(force: bool = False) -> dict[str, Any]:
    """Stage the latest release and restart into it (see the module's docstring)."""
    if not _lock.acquire(blocking=False):
        raise UpdateError("busy", "An update is already under way.")
    try:
        if _restart:
            raise UpdateError("busy", "An update is already under way.")
        reason = why_not()
        if reason:
            raise UpdateError(reason, "This copy of REINS Edu can't update itself from the dashboard.")
        info = check(force=True).get("info")
        if not available(info):
            raise UpdateError("none", "There is no newer version.")
        active = class_active()
        if active and not force:
            raise UpdateError("class_active", "A class is going on.", messages=active, minutes=ACTIVE_MINUTES)
        backup = _backup(info["version"])
        archive = datadir.updates_dir() / "reins-edu.tar.gz"
        _download(info["file"], archive)
        staging = updater.staging_dir()
        unpack(archive, staging)
        archive.unlink(missing_ok=True)
        got = (staging / "VERSION").read_text(encoding="utf-8").strip() if (staging / "VERSION").is_file() else ""
        if got != info["version"] or not (staging / "backend" / "cli.py").is_file():
            shutil.rmtree(staging, ignore_errors=True)
            raise UpdateError("archive", "The release file isn't the version it claims to be.")
        updater.write_state({"state": "staged", "from": settings.VERSION, "to": info["version"],
                             "backup": str(backup), "at": time.time()})
        request_restart()
        return {"ok": True, "from": settings.VERSION, "to": info["version"]}
    finally:
        _lock.release()


def request_restart(delay: float = 1.0) -> None:
    """Stop the server shortly (so this request's answer gets out first); the
    launcher sees exit code 75 and does the rest."""
    global _restart
    _restart = True

    def stop() -> None:
        if SERVER is not None:
            SERVER.should_exit = True

    threading.Timer(delay, stop).start()


def restart_requested() -> bool:
    return _restart


async def keep_checking() -> None:
    """At startup (after a short pause) and then every few hours: check() itself
    goes to GitHub only once a day."""
    import asyncio

    await asyncio.sleep(30)
    while True:
        try:
            await asyncio.to_thread(check)
        except Exception:
            pass
        await asyncio.sleep(6 * 3600)

"""Swapping the program's files for a new version, and back.

The dashboard's "Update now" (backend/updates.py) downloads a release, checks
its fingerprint, unpacks it into data/updates/staging/ and stops the server
with exit code 75. The launcher (backend/launcher.py), which the start scripts
run, then calls `apply()` here and starts the server again. When the new server
has started it calls `mark_ok()`; if it fails to start, the launcher calls
`rollback()` and starts the previous version.

Only the program's own files change. A file is written only if the release has
it, a file is deleted only if the previous update installed it and this release
doesn't have it (data/updates/manifest.json lists what an update installed; the
first update deletes nothing), and nothing under data/, .venv/ or .git/ is ever
touched. Every file replaced
or deleted is copied to data/updates/previous/ first, so `rollback()` can put
it back. Files are replaced by renaming a complete copy over them, so a script
that is running at that moment keeps reading the old one.

The state of the last update is in data/updates/pending.json:
  staged       unpacked, waiting for the server to stop
  applied      the files are swapped, waiting for the new server to start
  ok           the new server started
  rolled-back  the new server didn't start; the previous files are back
  failed       the swap itself failed and was undone

Standard library only: this runs from the old version's environment.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from backend import datadir

APP_ROOT = datadir.APP_ROOT
# Never written by an update, wherever they are.
PROTECTED_TOP = {"data", ".venv", ".git"}


def updates_dir() -> Path:
    return datadir.updates_dir()


def _state_file() -> Path:
    return updates_dir() / "pending.json"


def _manifest_file() -> Path:
    return updates_dir() / "manifest.json"


def staging_dir() -> Path:
    return updates_dir() / "staging"


def previous_dir() -> Path:
    return updates_dir() / "previous"


def read_state() -> Optional[dict[str, Any]]:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_state(state: dict[str, Any]) -> None:
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read_manifest(path: Path) -> Optional[list[str]]:
    try:
        files = json.loads(path.read_text(encoding="utf-8"))
        return [f for f in files if isinstance(f, str)]
    except (OSError, ValueError):
        return None


def _protected(rel: str) -> bool:
    parts = rel.split("/")
    data_rel = None
    try:
        data_rel = datadir.data_dir().resolve().relative_to(APP_ROOT.resolve()).as_posix()
    except ValueError:
        pass  # the data folder is outside the program's folder
    if data_rel and (rel == data_rel or rel.startswith(data_rel + "/")):
        return True
    return parts[0] in PROTECTED_TOP or ".." in parts or rel.startswith("/")


def release_files(folder: Path) -> list[str]:
    """Every regular file under `folder`, as relative POSIX paths."""
    out = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out.append(p.relative_to(folder).as_posix())
    return out


def _put(src: Path, dst: Path) -> None:
    """Copy src over dst by renaming a complete copy into place."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".reins-update.tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _restore(added: Iterable[str], saved: Iterable[str]) -> None:
    prev = previous_dir()
    for rel in added:
        try:
            (APP_ROOT / rel).unlink()
        except FileNotFoundError:
            pass
    for rel in saved:
        if (prev / rel).is_file():
            _put(prev / rel, APP_ROOT / rel)


def apply() -> Optional[dict[str, Any]]:
    """Swap in the staged release. Returns the new state (None: nothing staged)."""
    state = read_state()
    if not state or state.get("state") != "staged":
        return state
    staging = staging_dir()
    prev = previous_dir()
    shutil.rmtree(prev, ignore_errors=True)
    prev.mkdir(parents=True, exist_ok=True)
    new_files = [f for f in release_files(staging) if not _protected(f)]
    old_manifest = _read_manifest(_manifest_file())
    if _manifest_file().is_file():
        shutil.copy2(_manifest_file(), prev / "manifest.json.reins")
    added: list[str] = []
    saved: list[str] = []  # replaced or removed: their old copies are in previous/
    removed: list[str] = []
    try:
        for rel in new_files:
            dst = APP_ROOT / rel
            if dst.is_file():
                (prev / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, prev / rel)
                saved.append(rel)
            else:
                added.append(rel)
            _put(staging / rel, dst)
        for rel in sorted(set(old_manifest or []) - set(new_files)):
            dst = APP_ROOT / rel
            if _protected(rel) or not dst.is_file():
                continue
            (prev / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, prev / rel)
            saved.append(rel)
            removed.append(rel)
            dst.unlink()
    except Exception as e:  # undo whatever was done, and stay on this version
        _restore(added, saved)
        state.update(state="failed", error=f"{type(e).__name__}: {e}", at=time.time())
        write_state(state)
        return state
    manifest = _manifest_file()
    tmp = manifest.with_name(manifest.name + ".tmp")
    tmp.write_text(json.dumps(new_files), encoding="utf-8")
    os.replace(tmp, manifest)
    state.update(state="applied", added=added, saved=saved, removed=removed, at=time.time())
    write_state(state)
    return state


def rollback() -> bool:
    """Put the previous version back after a failed start. True if it did."""
    state = read_state()
    if not state or state.get("state") != "applied":
        return False
    _restore(state.get("added", []), state.get("saved", []))
    old = previous_dir() / "manifest.json.reins"
    if old.is_file():
        _put(old, _manifest_file())
    else:
        _manifest_file().unlink(missing_ok=True)
    state.update(state="rolled-back", at=time.time())
    write_state(state)
    return True


def mark_ok() -> None:
    """Called by the new server once it has started."""
    state = read_state()
    if state and state.get("state") == "applied":
        state.update(state="ok", at=time.time())
        write_state(state)
        shutil.rmtree(staging_dir(), ignore_errors=True)


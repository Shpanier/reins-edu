"""Where the lecturer's own files live, kept apart from the program.

Everything that belongs to the lecturer is in one folder, the data folder, and
the program never writes anywhere else. An update replaces the program's files
and leaves this folder alone; a future hosted version gives each lecturer a
data folder of their own and runs the same code.

    data/                  REINS_DATA_DIR, or ../ReinsPrivateData next to the
                           program when a lecturer keeps one, or data/ inside it
      settings.env         the settings and API keys (REINS_ENV_FILE overrides)
      reins.db             accounts, students, chats, grades (DB_PATH overrides)
      exercises/           the labs (backend/packages.py)
      backups/             a copy before every update and every move
      updates/             a downloaded version, and the files it replaced
      logs/                the tunnels' logs
      bin/                 ngrok and cloudflared, when REINS Edu downloads them

Installs made before 1.1 kept .env and reins.db next to the code. When such an
install uses the default data/ folder, `migrate()` moves both into it once (with
a copy in backups/ first). An install that chose its own places (DB_PATH,
REINS_ENV_FILE, REINS_DATA_DIR) keeps them.

A private folder next to the program (../ReinsPrivateData) is the layout from
before 1.1, in which several copies of the program can share one folder of labs:
there the settings and the database stay next to each copy's code, as they were,
so one copy never picks up another's.

Standard library only: backend/updater.py and backend/launcher.py import it
before the program's packages are known to be installed.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent.parent

ENV_PREFIX, _OLD_ENV_PREFIX = "REINS_", "VERICLASS_"
DB_FILE, _OLD_DB_FILE = "reins.db", "vericlass.db"
PRIVATE_DIRS = ("ReinsPrivateData", "VeriClassPrivateData")
SETTINGS_FILE = "settings.env"
_LEGACY_ENV = ".env"


def _env(name: str) -> Optional[str]:
    return os.environ.get(ENV_PREFIX + name) or os.environ.get(_OLD_ENV_PREFIX + name) or None


def _private_dir() -> Optional[Path]:
    for name in PRIVATE_DIRS:
        if (APP_ROOT.parent / name).is_dir():
            return APP_ROOT.parent / name
    return None


def data_dir() -> Path:
    """The data folder: REINS_DATA_DIR, else a private folder next to the
    program (the layout before 1.1), else data/ inside the program's folder."""
    chosen = _env("DATA_DIR")
    if chosen:
        return Path(chosen).expanduser()
    return _private_dir() or APP_ROOT / "data"


def is_default() -> bool:
    """True when the data folder is the program's own data/ (nothing chose another)."""
    return not _env("DATA_DIR") and _private_dir() is None


def _shared_private_folder() -> bool:
    return not _env("DATA_DIR") and _private_dir() is not None


def env_file() -> Path:
    """The settings file: REINS_ENV_FILE; else data/settings.env; else the .env
    an older install keeps next to the code; else a new data/settings.env. With
    a private folder next to the program: .env next to the code, as before 1.1."""
    chosen = _env("ENV_FILE")
    if chosen:
        return Path(chosen).expanduser()
    if _shared_private_folder():
        return APP_ROOT / _LEGACY_ENV
    new = data_dir() / SETTINGS_FILE
    if new.is_file():
        return new
    legacy = APP_ROOT / _LEGACY_ENV
    if legacy.is_file():
        return legacy
    return new


def _legacy_db() -> Optional[Path]:
    for name in (DB_FILE, _OLD_DB_FILE):
        if (APP_ROOT / name).is_file():
            return APP_ROOT / name
    return None


def db_path() -> Path:
    """The database file: DB_PATH (relative to the program's folder); else
    data/reins.db; else the database an older install keeps next to the code;
    else a new data/reins.db. With a private folder next to the program: next
    to the code, as before 1.1."""
    chosen = os.environ.get("DB_PATH", "").strip()
    if chosen:
        p = Path(chosen).expanduser()
        return p if p.is_absolute() else APP_ROOT / p
    if _shared_private_folder():
        return _legacy_db() or APP_ROOT / DB_FILE
    new = data_dir() / DB_FILE
    if new.is_file():
        return new
    return _legacy_db() or new


def backups_dir() -> Path:
    return data_dir() / "backups"


def updates_dir() -> Path:
    return data_dir() / "updates"


def logs_dir() -> Path:
    return data_dir() / "logs"


def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def backup_db(src: Path, dest: Path) -> None:
    """A consistent copy of a SQLite database, even while it is in use."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(src)) as s, sqlite3.connect(str(dest)) as d:
        s.backup(d)
    d.close()
    s.close()


def _private_file(path: Path) -> None:
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows: the folder's own permissions apply


def _clear_setting(path: Path, key: str) -> None:
    """Empty KEY= in a settings file, leaving every other line as it is."""
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    out = [f"{key}=" if line.split("=", 1)[0].strip().removeprefix("export ").strip() == key
           else line for line in lines]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    _private_file(tmp)
    os.replace(tmp, path)


def migrate() -> list[str]:
    """Move .env and the database of an install from before 1.1 into data/.

    Only for the default layout, and only for files nobody pointed elsewhere.
    Run it once at startup, after the check that no other copy of the server is
    running on this folder. Returns what was moved, for the console."""
    if not is_default():
        return []
    moved: list[str] = []
    data = data_dir()
    backup = backups_dir() / f"{stamp()}-before-data-folder"

    legacy_env = APP_ROOT / _LEGACY_ENV
    new_env = data / SETTINGS_FILE
    if not _env("ENV_FILE") and legacy_env.is_file() and not new_env.exists():
        backup.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_env, backup / _LEGACY_ENV)
        _private_file(backup / _LEGACY_ENV)
        data.mkdir(parents=True, exist_ok=True)
        os.replace(legacy_env, new_env)
        _private_file(new_env)
        moved.append(f"{_LEGACY_ENV} -> {new_env}")

    legacy_db = _legacy_db()
    new_db = data / DB_FILE
    chosen = os.environ.get("DB_PATH", "").strip()
    # Before 1.1 the settings template itself said DB_PATH=reins.db, so that value
    # means "the default place", not a choice: it moves too, and the line is emptied.
    template = bool(chosen) and chosen.removeprefix("./") in (DB_FILE, _OLD_DB_FILE)
    if template and (legacy_db is None or not new_db.exists()):
        _clear_setting(env_file(), "DB_PATH")
        os.environ.pop("DB_PATH", None)
        chosen = ""
    if not chosen and legacy_db and not new_db.exists():
        backup.mkdir(parents=True, exist_ok=True)
        backup_db(legacy_db, backup / legacy_db.name)
        # Fold the write-ahead log into the main file, so moving one file moves everything.
        with sqlite3.connect(str(legacy_db)) as c:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.close()
        data.mkdir(parents=True, exist_ok=True)
        os.replace(legacy_db, new_db)
        for suffix in ("-wal", "-shm"):
            side = legacy_db.with_name(legacy_db.name + suffix)
            if side.exists():
                side.unlink()
        moved.append(f"{legacy_db.name} -> {new_db}")
    return moved

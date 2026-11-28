"""The lecturer's files in one data folder, apart from the program (backend/datadir.py),
and the one-time move of an install from before 1.1."""
import sqlite3
from pathlib import Path

import pytest

from backend import datadir

_ENV = ("REINS_DATA_DIR", "VERICLASS_DATA_DIR", "REINS_ENV_FILE", "VERICLASS_ENV_FILE", "DB_PATH")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    """An empty program folder, with nothing in the environment choosing places."""
    root = tmp_path / "REINS-Edu"
    (root / "backend").mkdir(parents=True)
    monkeypatch.setattr(datadir, "APP_ROOT", root)
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)
    return root


def _db(path: Path, rows: int = 3) -> None:
    c = sqlite3.connect(str(path))
    c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
    c.executemany("INSERT INTO users (name) VALUES (?)", [(f"u{i}",) for i in range(rows)])
    c.commit()
    c.close()


def _count(path: Path) -> int:
    c = sqlite3.connect(str(path))
    try:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        c.close()


def test_a_new_install_keeps_everything_in_data(app):
    assert datadir.data_dir() == app / "data"
    assert datadir.is_default()
    assert datadir.env_file() == app / "data" / "settings.env"
    assert datadir.db_path() == app / "data" / "reins.db"
    assert datadir.migrate() == []


def test_an_older_install_is_found_where_it_is_and_then_moved(app):
    (app / ".env").write_text("ANTHROPIC_API_KEY=sk-test\n", encoding="utf-8")
    _db(app / "reins.db")
    assert datadir.env_file() == app / ".env"
    assert datadir.db_path() == app / "reins.db"

    moved = datadir.migrate()

    assert len(moved) == 2
    assert not (app / ".env").exists() and not (app / "reins.db").exists()
    assert datadir.env_file() == app / "data" / "settings.env"
    assert datadir.db_path() == app / "data" / "reins.db"
    assert "sk-test" in (app / "data" / "settings.env").read_text(encoding="utf-8")
    assert _count(app / "data" / "reins.db") == 3
    backups = list((app / "data" / "backups").iterdir())
    assert len(backups) == 1
    assert (backups[0] / ".env").is_file() and _count(backups[0] / "reins.db") == 3
    assert datadir.migrate() == []  # once only


def test_the_write_ahead_log_moves_with_the_database(app):
    """Rows still only in reins.db-wal, as a crash leaves them, move too. (Every
    connection is closed first: the move runs before the server opens the database,
    and Windows wouldn't move an open file anyway.)"""
    keep_log = getattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", None)
    if keep_log is None:
        pytest.skip("needs Python 3.12's Connection.setconfig")
    c = sqlite3.connect(str(app / "reins.db"))
    c.setconfig(keep_log, True)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
    c.executemany("INSERT INTO users (name) VALUES (?)", [(f"u{i}",) for i in range(5)])
    c.commit()
    c.close()
    assert (app / "reins.db-wal").stat().st_size > 0  # the rows are still in the log only

    datadir.migrate()

    assert _count(app / "data" / "reins.db") == 5
    assert not (app / "reins.db-wal").exists() and not (app / "reins.db").exists()


def test_the_old_templates_db_path_line_is_not_a_choice(app, monkeypatch):
    """Before 1.1 the settings template said DB_PATH=reins.db: that moves too."""
    (app / ".env").write_text("LLM_PROVIDER=gemini\nDB_PATH=reins.db\n", encoding="utf-8")
    monkeypatch.setenv("DB_PATH", "reins.db")  # as load_dotenv would have set it
    _db(app / "reins.db")
    datadir.migrate()
    import os

    assert "DB_PATH" not in os.environ
    text = (app / "data" / "settings.env").read_text(encoding="utf-8")
    assert "DB_PATH=\n" in text and "LLM_PROVIDER=gemini" in text
    assert datadir.db_path() == app / "data" / "reins.db"
    assert _count(app / "data" / "reins.db") == 3


def test_a_place_the_lecturer_chose_is_kept(app, monkeypatch, tmp_path):
    elsewhere = tmp_path / "mine.db"
    _db(elsewhere)
    (app / ".env").write_text(f"DB_PATH={elsewhere}\n", encoding="utf-8")
    monkeypatch.setenv("DB_PATH", str(elsewhere))
    datadir.migrate()
    assert datadir.db_path() == elsewhere
    assert (app / "data" / "settings.env").is_file()  # the settings still move


def test_a_private_folder_next_to_the_program_keeps_the_old_layout(app):
    private = app.parent / "VeriClassPrivateData"
    private.mkdir()
    (app / ".env").write_text("X=1\n", encoding="utf-8")
    _db(app / "vericlass.db")
    assert datadir.data_dir() == private and not datadir.is_default()
    assert datadir.migrate() == []
    assert datadir.env_file() == app / ".env"
    assert datadir.db_path() == app / "vericlass.db"


def test_copies_sharing_a_private_folder_never_write_settings_or_a_database_into_it(app):
    """Several worktrees next to one ../VeriClassPrivateData: each keeps its own."""
    private = app.parent / "VeriClassPrivateData"
    private.mkdir()
    assert datadir.env_file() == app / ".env"
    assert datadir.db_path() == app / "reins.db"
    (private / "settings.env").write_text("X=1\n", encoding="utf-8")
    _db(private / "reins.db")
    assert datadir.env_file() == app / ".env" and datadir.db_path() == app / "reins.db"


def test_reins_data_dir_keeps_the_old_layout(app, monkeypatch, tmp_path):
    monkeypatch.setenv("REINS_DATA_DIR", str(tmp_path / "elsewhere"))
    (app / ".env").write_text("X=1\n", encoding="utf-8")
    assert datadir.migrate() == []
    assert (app / ".env").is_file()

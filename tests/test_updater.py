"""Swapping the program's files for a new version and back (backend/updater.py)."""
import pytest

from backend import datadir, updater


@pytest.fixture()
def app(tmp_path, monkeypatch):
    root = tmp_path / "REINS-Edu"
    for rel, text in {"backend/cli.py": "old cli", "start.sh": "old start", "notes.txt": "the lecturer's",
                      "data/reins.db": "the database", "data/exercises/lab/exercise.yaml": "a lab"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    monkeypatch.setattr(datadir, "APP_ROOT", root)
    monkeypatch.setattr(updater, "APP_ROOT", root)
    monkeypatch.setenv("REINS_DATA_DIR", str(root / "data"))
    return root


def _stage(files: dict[str, str], to: str = "9.9.9") -> None:
    staging = updater.staging_dir()
    for rel, text in files.items():
        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).write_text(text, encoding="utf-8")
    updater.write_state({"state": "staged", "from": "1.1.0", "to": to})


def _read(root, rel):
    return (root / rel).read_text(encoding="utf-8")


def test_apply_swaps_the_programs_files_and_nothing_else(app):
    _stage({"backend/cli.py": "new cli", "backend/new.py": "added", "start.sh": "new start"})
    state = updater.apply()
    assert state["state"] == "applied"
    assert _read(app, "backend/cli.py") == "new cli" and _read(app, "backend/new.py") == "added"
    assert _read(app, "notes.txt") == "the lecturer's"  # not part of the release: untouched
    assert _read(app, "data/reins.db") == "the database"
    assert (updater.previous_dir() / "backend/cli.py").read_text(encoding="utf-8") == "old cli"
    assert sorted(state["added"]) == ["backend/new.py"]


def test_rollback_puts_the_previous_version_back(app):
    _stage({"backend/cli.py": "broken", "backend/new.py": "added"})
    updater.apply()
    assert updater.rollback() is True
    assert _read(app, "backend/cli.py") == "old cli"
    assert not (app / "backend/new.py").exists()
    assert updater.read_state()["state"] == "rolled-back"
    assert updater.rollback() is False  # only once


def test_a_started_version_is_kept(app):
    _stage({"backend/cli.py": "new cli"})
    updater.apply()
    updater.mark_ok()
    assert updater.read_state()["state"] == "ok"
    assert updater.rollback() is False
    assert not updater.staging_dir().exists()


def test_files_the_last_update_installed_go_when_a_release_drops_them(app):
    _stage({"backend/cli.py": "v2", "backend/gone_later.py": "v2 only"})
    updater.apply()
    updater.mark_ok()
    _stage({"backend/cli.py": "v3"}, to="9.9.10")
    state = updater.apply()
    assert state["removed"] == ["backend/gone_later.py"]
    assert not (app / "backend/gone_later.py").exists()
    assert _read(app, "notes.txt") == "the lecturer's"  # never installed by an update: kept
    updater.rollback()
    assert _read(app, "backend/gone_later.py") == "v2 only" and _read(app, "backend/cli.py") == "v2"


def test_an_update_never_writes_into_data_venv_or_git(app):
    _stage({"backend/cli.py": "new", "data/reins.db": "overwritten!", ".venv/x": "no", ".git/config": "no"})
    updater.apply()
    assert _read(app, "data/reins.db") == "the database"
    assert not (app / ".venv").exists() and not (app / ".git").exists()


def test_a_swap_that_fails_halfway_is_undone(app, monkeypatch):
    _stage({"backend/cli.py": "new cli", "start.sh": "new start"})
    real = updater._put
    calls = []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 2:
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(updater, "_put", flaky)
    state = updater.apply()
    monkeypatch.setattr(updater, "_put", real)
    assert state["state"] == "failed" and "disk full" in state["error"]
    assert _read(app, "backend/cli.py") == "old cli" and _read(app, "start.sh") == "old start"


def test_nothing_staged_nothing_done(app):
    assert updater.apply() is None
    assert updater.rollback() is False

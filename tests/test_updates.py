"""New versions and the dashboard's "Update now" (backend/updates.py, routes/updates.py)."""
import hashlib
import io
import tarfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import db, deps, settings, updater, updates
from backend.main import app

LOCAL = ("127.0.0.1", 50123)


def _info(version="9.9.9", sha="a" * 64, url="https://github.com/x/releases/download/v9.9.9/reins-edu.tar.gz"):
    return {"version": version, "date": "2026-11-29", "security": False,
            "notes": {"en": ["A wizard"], "he": ["אשף"]},
            "files": {"tar.gz": {"name": "reins-edu.tar.gz", "url": url, "sha256": sha, "size": 10}}}


@pytest.fixture()
def fresh(monkeypatch, tmp_path):
    """Checks on, the cache and the update state in a folder of their own."""
    monkeypatch.setenv("REINS_UPDATE_CHECK", "on")
    monkeypatch.setattr(updates.datadir, "updates_dir", lambda: tmp_path / "updates")
    monkeypatch.setattr(updater.datadir, "updates_dir", lambda: tmp_path / "updates")
    monkeypatch.setattr(updates.datadir, "backups_dir", lambda: tmp_path / "backups")
    monkeypatch.setattr(updates, "_restart", False)
    return tmp_path


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_version_json_is_checked_field_by_field():
    good = updates.validate(_info())
    assert good["version"] == "9.9.9" and good["file"]["sha256"] == "a" * 64
    assert good["notes"]["he"] == ["אשף"]
    for bad in (_info(version="v9"), _info(sha="xyz"), _info(url="http://example.com/x.tar.gz"), [], {"version": "1.2.3"}):
        with pytest.raises(ValueError):
            updates.validate(bad)
    assert updates.validate(_info(url="http://127.0.0.1:8096/reins-edu.tar.gz"))  # the CI's own server


def test_a_newer_version_is_newer():
    assert updates.available({"version": "99.0.0"})
    assert not updates.available({"version": settings.VERSION})
    assert not updates.available({"version": "0.9.0"})
    assert not updates.available(None)
    assert updates.parse_version("1.10.0") > updates.parse_version("1.9.9")


def test_github_is_asked_at_most_once_a_day(fresh, monkeypatch):
    calls = []
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: calls.append(1) or _Resp(_info()))
    assert updates.check()["info"]["version"] == "9.9.9"
    updates.check()
    assert len(calls) == 1
    updates.check(force=True)
    assert len(calls) == 2
    status = updates.status()
    assert status["available"] is True and status["latest"]["version"] == "9.9.9"


def test_offline_keeps_what_it_knew(fresh, monkeypatch):
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: _Resp(_info()))
    updates.check(force=True)

    def offline(*a, **k):
        raise OSError("no network")

    monkeypatch.setattr(updates.httpx, "get", offline)
    c = updates.check(force=True)
    assert c["info"]["version"] == "9.9.9" and "no network" in c["error"]


def test_the_check_can_be_turned_off(fresh, monkeypatch):
    monkeypatch.setenv("REINS_UPDATE_CHECK", "off")
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: pytest.fail("asked GitHub"))
    assert updates.check(force=True) == {}
    assert updates.status()["enabled"] is False


def _tarball(files: dict[str, str], extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = 0o755 if name.endswith(".sh") else 0o644
            tar.addfile(ti, io.BytesIO(data))
        for ti in extra or []:
            tar.addfile(ti)
    return buf.getvalue()


def test_unpack_strips_the_prefix_and_keeps_the_run_bits(tmp_path):
    archive = tmp_path / "r.tar.gz"
    link = tarfile.TarInfo("reins-edu/link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    archive.write_bytes(_tarball({"reins-edu/VERSION": "9.9.9\n", "reins-edu/start.sh": "#!/bin/sh"}, [link]))
    updates.unpack(archive, tmp_path / "out")
    assert (tmp_path / "out" / "VERSION").read_text() == "9.9.9\n"
    assert not (tmp_path / "out" / "link").exists()
    import os
    if os.name != "nt":
        assert os.access(tmp_path / "out" / "start.sh", os.X_OK)


@pytest.mark.parametrize("name", ["reins-edu/../evil.txt", "/etc/evil", "other/file.txt"])
def test_unpack_refuses_paths_outside_the_release(tmp_path, name):
    archive = tmp_path / "r.tar.gz"
    archive.write_bytes(_tarball({name: "x"}))
    with pytest.raises(updates.UpdateError):
        updates.unpack(archive, tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()


class _Stream:
    def __init__(self, data: bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_bytes(self, n):
        yield self.data


def test_a_download_that_doesnt_match_its_fingerprint_is_thrown_away(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.httpx, "stream", lambda *a, **k: _Stream(b"tampered"))
    dest = tmp_path / "r.tar.gz"
    with pytest.raises(updates.UpdateError) as e:
        updates._download({"url": "https://x/r.tar.gz", "sha256": "0" * 64}, dest)
    assert e.value.reason == "fingerprint" and not dest.exists()


def _ready_to_update(fresh, monkeypatch, payload: bytes, version="9.9.9", quiet_class=True):
    """Everything "Update now" needs, faked; quiet_class: other tests' students
    wrote recently in the shared test database, so by default nobody did."""
    if quiet_class:
        monkeypatch.setattr(updates, "class_active", lambda minutes=10: 0)
    sha = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: _Resp(_info(version=version, sha=sha)))
    monkeypatch.setattr(updates.httpx, "stream", lambda *a, **k: _Stream(payload))
    monkeypatch.setenv("REINS_LAUNCHER", "1")
    monkeypatch.setattr(updates, "SERVER", type("S", (), {"should_exit": False})())
    monkeypatch.setattr(updates, "managed_by_git", lambda: False)
    monkeypatch.setattr(updates, "request_restart", lambda delay=1.0: None)


def test_update_now_stages_the_release_and_backs_up_first(fresh, monkeypatch):
    payload = _tarball({"reins-edu/VERSION": "9.9.9\n", "reins-edu/backend/cli.py": "new"})
    _ready_to_update(fresh, monkeypatch, payload)
    db.init_schema()
    r = updates.apply()
    assert r["to"] == "9.9.9"
    st = updater.read_state()
    assert st["state"] == "staged" and st["from"] == settings.VERSION
    assert (updater.staging_dir() / "backend" / "cli.py").read_text() == "new"
    assert Path(st["backup"]).is_dir() and any(Path(st["backup"]).iterdir())


def test_a_release_that_isnt_the_version_it_claims_is_refused(fresh, monkeypatch):
    payload = _tarball({"reins-edu/VERSION": "1.0.0\n", "reins-edu/backend/cli.py": "old"})
    _ready_to_update(fresh, monkeypatch, payload)
    db.init_schema()
    with pytest.raises(updates.UpdateError) as e:
        updates.apply()
    assert e.value.reason == "archive" and updater.read_state() is None


def test_no_update_during_a_class_unless_the_lecturer_insists(fresh, monkeypatch):
    payload = _tarball({"reins-edu/VERSION": "9.9.9\n", "reins-edu/backend/cli.py": "new"})
    _ready_to_update(fresh, monkeypatch, payload, quiet_class=False)
    db.init_schema()
    sid = f"upd-{time.time()}"
    with db.conn() as c:
        uid = c.execute("INSERT INTO users (username, login_code, role) VALUES (?, ?, 'student')",
                        (sid, sid)).lastrowid
        c.execute("INSERT INTO sessions (id, user_id, exercise, mode, variant) VALUES (?, ?, 'x', 'normal', 'default')",
                  (sid, uid))
        c.execute("INSERT INTO messages (session_id, role, body, mode_at_time) VALUES (?, 'user', 'hi', 'normal')", (sid,))
    try:
        with pytest.raises(updates.UpdateError) as e:
            updates.apply()
        assert e.value.reason == "class_active"
        assert updates.apply(force=True)["to"] == "9.9.9"
    finally:
        with db.conn() as c:
            c.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
            c.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            c.execute("DELETE FROM users WHERE id = ?", (uid,))


def test_a_git_worktree_is_updated_with_git(fresh, monkeypatch, tmp_path):
    monkeypatch.setattr(updates.datadir, "APP_ROOT", tmp_path)
    (tmp_path / ".git").write_text("gitdir: /somewhere/.git/worktrees/x\n")
    assert updates.why_not() == "git"


def test_without_the_launcher_the_button_explains(fresh, monkeypatch):
    monkeypatch.delenv("REINS_LAUNCHER", raising=False)
    monkeypatch.setattr(updates, "managed_by_git", lambda: False)
    assert updates.why_not() == "launcher"
    with pytest.raises(updates.UpdateError) as e:
        updates.apply()
    assert e.value.reason == "launcher"


def test_the_routes_are_for_the_lecturer_only(fresh, monkeypatch):
    monkeypatch.setattr(updates.httpx, "get", lambda *a, **k: _Resp(_info()))
    with TestClient(app, client=LOCAL) as client:
        assert client.get("/api/updates").status_code == 401
        h = {"X-Reins-Local-Token": deps.ensure_local_token()}
        s = client.post("/api/updates/check", headers=h).json()
        assert s["current"] == settings.VERSION and s["available"] is True
        r = client.post("/api/updates/apply", json={}, headers=h)
        assert r.status_code == 409 and r.json()["detail"]["reason"] in ("launcher", "git")

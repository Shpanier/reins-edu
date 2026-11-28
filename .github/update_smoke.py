"""CI: "Update now" from end to end, on a real install.

    python .github/update_smoke.py <work folder>

1. Installs this commit into <work>/app the way a release does (git archive),
   with the default data folder, and starts it through the launcher, as the
   start scripts do. Creates the first lecturer account.
2. Publishes release 9.9.9 of the same code on a local web server and presses
   "Update now": the server must come back as 9.9.9, with the account intact.
3. Publishes 9.9.10, whose server can't start: the launcher must put 9.9.9 back.
4. Publishes 9.9.11 with a wrong fingerprint: the update must be refused.

Standard library only (plus .github/release.py), so any Python runs it. Needs
git and uv on the PATH.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import signal
import socketserver
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import release  # noqa: E402

WORK = Path(sys.argv[1]).resolve()
APP, WWW, SRC = WORK / "app", WORK / "www", WORK / "src"
FILES_PORT, APP_PORT = 8096, 8097
BASE = f"http://127.0.0.1:{APP_PORT}"
failed: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> bool:
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)
    if not ok:
        failed.append(name)
        print(f"::error title=Update test::{name}: {str(detail)[:300]}")
    return ok


def call(method: str, path: str, body: object = None, token: str | None = None) -> tuple[int, object]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Reins-Local-Token"] = token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw.decode())
    except ValueError:
        return status, raw.decode("utf-8", "replace")


def this_commit(dest: Path) -> None:
    data = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=ROOT, check=True,
                          capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")


def publish(version: str, broken: bool = False, bad_fingerprint: bool = False) -> None:
    src = SRC / version
    shutil.copytree(SRC / "base", src)
    (src / "VERSION").write_text(version + "\n", encoding="utf-8")
    if broken:
        main = src / "backend" / "main.py"
        main.write_text('raise SystemExit("this release is broken on purpose")\n' + main.read_text(encoding="utf-8"),
                        encoding="utf-8")
    out = WWW / version
    info = release.build(src, version, out, f"http://127.0.0.1:{FILES_PORT}/{version}")
    if bad_fingerprint:
        info["files"]["tar.gz"]["sha256"] = "0" * 64
    (WWW / "version.json").write_text(json.dumps(info), encoding="utf-8")


def serve_files() -> None:
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(WWW), **k)  # noqa: E731
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a, **k: None
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", FILES_PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def wait_for(pred, seconds: float, what: str):
    t0 = time.time()
    last = None
    while time.time() - t0 < seconds:
        try:
            last = pred()
            if last:
                return last
        except (OSError, ValueError):
            pass
        time.sleep(2)
    check(what, False, f"not within {seconds:.0f} s (last: {last})")
    return None


def version_now(token: str):
    status, s = call("GET", "/api/updates", token=token)
    return s if status == 200 and isinstance(s, dict) else None


def main() -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    for d in (APP, WWW, SRC / "base"):
        d.mkdir(parents=True)
    this_commit(APP)
    this_commit(SRC / "base")
    current = (APP / "VERSION").read_text(encoding="utf-8").strip()
    serve_files()
    publish("9.9.9")

    uv = shutil.which("uv")
    if not uv:
        sys.exit("uv isn't on the PATH")
    subprocess.run([uv, "sync", "--frozen"], cwd=APP, check=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("REINS_", "VERICLASS_")) and k != "DB_PATH"}
    env.update(REINS_UPDATE_URL=f"http://127.0.0.1:{FILES_PORT}/version.json", REINS_UPDATE_CHECK="on",
               REINS_UPDATE_HEALTH_TIMEOUT="120", PYTHONUTF8="1")
    log = open(WORK / "launcher.log", "w", encoding="utf-8")
    kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    proc = subprocess.Popen([uv, "run", "--frozen", "python", "-m", "backend.launcher", "--no-browser",
                             "--port", str(APP_PORT)], cwd=APP, env=env, stdout=log, stderr=subprocess.STDOUT, **kw)
    try:
        ok = wait_for(lambda: call("GET", "/healthz")[0] == 200, 240, "the installed copy starts")
        if not ok:
            return
        check("its data is in the default data folder", (APP / "data" / "reins.db").is_file()
              and (APP / "data" / "settings.env").is_file() and not (APP / ".env").exists())
        token = (APP / "data" / ".local-token").read_text(encoding="utf-8").strip()
        status, r = call("POST", "/api/setup/teacher", {"name": "Update Test", "username": "lecturer",
                                                         "password": "Update-test-2026"})
        check("the first lecturer account", status in (200, 201), r)

        status, s = call("POST", "/api/updates/check", token=token)
        check("9.9.9 is offered", status == 200 and s.get("available") and s["latest"]["version"] == "9.9.9", s)
        check("the button can run here", s.get("can_apply") is True, s)
        status, r = call("POST", "/api/updates/apply", {"force": True}, token=token)
        check("\"Update now\" starts", status == 200 and r.get("to") == "9.9.9", r)
        s = wait_for(lambda: (v := version_now(token)) and v["current"] == "9.9.9" and v, 300,
                     "the server comes back as 9.9.9")
        if s:
            check("the update is recorded as ok", (s.get("last") or {}).get("state") == "ok", s.get("last"))
        status, r = call("POST", "/api/login", {"code": "lecturer", "password": "Update-test-2026"})
        check("the lecturer's account is still there", status == 200, r)
        check("a backup was made first", any((APP / "data" / "backups").glob("*-before-9.9.9")))

        publish("9.9.10", broken=True)
        call("POST", "/api/updates/check", token=token)
        status, r = call("POST", "/api/updates/apply", {"force": True}, token=token)
        check("\"Update now\" to a broken 9.9.10 starts", status == 200, r)
        s = wait_for(lambda: (v := version_now(token)) and (v.get("last") or {}).get("state") == "rolled-back" and v,
                     300, "the launcher puts 9.9.9 back")
        if s:
            check("back on 9.9.9", s["current"] == "9.9.9", s)

        publish("9.9.11", bad_fingerprint=True)
        call("POST", "/api/updates/check", token=token)
        status, r = call("POST", "/api/updates/apply", {"force": True}, token=token)
        check("a file with the wrong fingerprint is refused", status == 502
              and isinstance(r, dict) and r.get("detail", {}).get("reason") == "fingerprint", r)
        v = version_now(token)
        check("still on 9.9.9 after that", bool(v) and v["current"] == "9.9.9", v)
        check(f"(started as {current})", True)
    finally:
        if os.name == "nt":
            subprocess.call(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL)
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        if failed:
            print((WORK / "launcher.log").read_text(encoding="utf-8", errors="replace")[-6000:])
    print("FAILED: " + ", ".join(failed) if failed else "all update checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

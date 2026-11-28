"""What the start scripts run: the server, again after an update.

start.sh, start.command and start.bat run `python -m backend.launcher`, which
runs the server (backend/cli.py) as a child process and waits for it:

  exit code 75   the dashboard's "Update now" staged a new version: swap the
                 files (backend/updater.py), bring the packages in line with
                 the new uv.lock, and start the server again.
  any other      stop, with the same exit code. If the server that failed was
  non-zero       the first start of a new version, put the previous version
                 back and start that one instead.

The first start of a new version must reach "ok" (backend/main.py calls
updater.mark_ok() once it is up) within REINS_UPDATE_HEALTH_TIMEOUT seconds
(default 120); a server that hangs instead is stopped and rolled back too.

Standard library only, and the loop lives here rather than in the start
scripts: Windows reads a running .bat file line by line from disk, so an
update that replaced start.bat mid-loop would run lines of the new file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from typing import Optional

from backend import datadir, updater

RESTART_FOR_UPDATE = 75
APP_ROOT = datadir.APP_ROOT


def _health_timeout() -> float:
    try:
        return float(os.environ.get("REINS_UPDATE_HEALTH_TIMEOUT", "") or 120)
    except ValueError:
        return 120.0


def _sync_packages() -> None:
    """A new version may need other packages (its uv.lock): install them now."""
    uv = shutil.which("uv")
    if not uv:
        print("  (uv isn't on the PATH: the packages are left as they are)", flush=True)
        return
    print("==> Installing the packages the new version needs...", flush=True)
    subprocess.call([uv, "sync", "--frozen"], cwd=str(APP_ROOT))


def _run(args: list[str], env: dict[str, str], watch: bool) -> int:
    proc = subprocess.Popen([sys.executable, "-m", "backend.cli", *args], cwd=str(APP_ROOT), env=env)
    try:
        if not watch:
            return proc.wait()
        deadline = time.monotonic() + _health_timeout()
        while True:
            code = proc.poll()
            if code is not None:
                return code
            state = updater.read_state() or {}
            if state.get("state") != "applied":
                return proc.wait()  # it started: from here on, an ordinary run
            if time.monotonic() > deadline:
                print("\n  The new version didn't start in time: going back to the previous one.", flush=True)
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                return 1
            time.sleep(1)
    except KeyboardInterrupt:  # Ctrl+C reaches the server too; let it finish
        try:
            proc.wait(timeout=20)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            proc.kill()
        raise


def main(argv: Optional[list[str]] = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    env = dict(os.environ, REINS_LAUNCHER="1", PYTHONUTF8="1")
    first = True
    while True:
        run_args = args if first or "--no-browser" in args else [*args, "--no-browser"]
        first = False
        state = updater.read_state() or {}
        try:
            code = _run(run_args, env, watch=state.get("state") == "applied")
        except KeyboardInterrupt:
            sys.exit(130)
        if code == RESTART_FOR_UPDATE:
            print("\n==> Updating REINS Edu...", flush=True)
            new = updater.apply() or {}
            if new.get("state") == "applied":
                _sync_packages()
                print(f"==> Starting version {new.get('to')}...", flush=True)
            else:
                print(f"  The update didn't go in ({new.get('error') or new.get('state')}). "
                      "Starting the same version again.", flush=True)
            continue
        if code != 0 and updater.rollback():
            back = updater.read_state() or {}
            print(f"\n==> Version {back.get('to')} didn't start. Back to version {back.get('from')}.",
                  flush=True)
            _sync_packages()
            continue
        sys.exit(code)


if __name__ == "__main__":
    main()

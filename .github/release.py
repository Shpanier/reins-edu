"""Build a release's files: reins-edu.tar.gz and reins-edu.zip (every path under
reins-edu/), a .sha256 file for each, version.json for the dashboards' update
check (backend/updates.py), and notes.md for the GitHub release page.

    python3 .github/release.py --tag v1.1.0 --repo Shpanier/reins-edu --out dist

The files are the commit's own (git archive, so .gitattributes export-ignore
applies). The notes come from the version's section of CHANGELOG.md: "- [en] ..."
and "- [he] ..." lines, and "Security: yes" for a security update.

The CI's update test (.github/update_smoke.py) imports build() to make releases
of a folder, with its own version number and a local address.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "reins-edu"


def changelog(version: str, path: Path = ROOT / "CHANGELOG.md") -> dict:
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    m = re.search(rf"^## {re.escape(version)}\b.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    body = m.group(1) if m else ""
    notes = {"en": [], "he": []}
    for line in body.splitlines():
        lm = re.match(r"^\s*[-*]\s*\[(en|he)\]\s*(.+?)\s*$", line)
        if lm:
            notes[lm.group(1)].append(lm.group(2))
    security = bool(re.search(r"^\s*Security:\s*yes\s*$", body, re.M | re.I))
    return {"notes": notes, "security": security}


def _files(src: Path) -> list[Path]:
    return sorted(p for p in src.rglob("*") if p.is_file() and not p.is_symlink())


def build(src: Path, version: str, out: Path, base_url: str, date: str | None = None) -> dict:
    """Pack the folder src as release `version` into out/, for downloads from base_url."""
    out.mkdir(parents=True, exist_ok=True)
    tgz, zp = out / f"{PREFIX}.tar.gz", out / f"{PREFIX}.zip"
    with tarfile.open(tgz, "w:gz") as tar:
        root = tarfile.TarInfo(PREFIX)
        root.type, root.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(root)
        for p in _files(src):
            rel = p.relative_to(src).as_posix()
            ti = tar.gettarinfo(str(p), arcname=f"{PREFIX}/{rel}")
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            with open(p, "rb") as f:
                tar.addfile(ti, f)
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in _files(src):
            z.write(p, f"{PREFIX}/{p.relative_to(src).as_posix()}")
    files = {}
    for kind, path in (("tar.gz", tgz), ("zip", zp)):
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        (out / f"{path.name}.sha256").write_text(f"{sha}  {path.name}\n", encoding="utf-8")
        files[kind] = {"name": path.name, "url": f"{base_url.rstrip('/')}/{path.name}",
                       "sha256": sha, "size": path.stat().st_size}
    log = changelog(version, src / "CHANGELOG.md")
    info = {"version": version, "date": date or datetime.date.today().isoformat(),
            "security": log["security"], "notes": log["notes"], "files": files}
    (out / "version.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"REINS Edu {version}", ""]
    lines += [f"- {n}" for n in log["notes"]["en"]]
    if log["notes"]["he"]:
        lines += ["", '<div dir="rtl">', ""] + [f"- {n}" for n in log["notes"]["he"]] + ["", "</div>"]
    if log["security"]:
        lines = ["**Security update.**", ""] + lines
    lines += ["", "Update from the dashboard, or run the install line again: "
              "https://github.com/Shpanier/reins-edu#install"]
    (out / "notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return info


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", default="dist")
    a = ap.parse_args()
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if a.tag != f"v{version}":
        sys.exit(f"The tag {a.tag} doesn't match VERSION ({version}).")
    with tempfile.TemporaryDirectory() as tmp:
        data = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp, filter="data")
        info = build(Path(tmp), version, ROOT / a.out,
                     f"https://github.com/{a.repo}/releases/download/{a.tag}")
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

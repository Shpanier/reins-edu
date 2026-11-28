"""The sample package in examples/ stays a valid exercise, a model of what the
dashboard's wizard writes."""
from pathlib import Path

from backend import packages

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_the_sample_lab_is_a_valid_package():
    r = packages.validate_package(EXAMPLES / "first-lab")
    assert r["ok"], r["errors"]
    s = r["summary"]
    assert s["exercise_id"] == "first-lab" and s["pacing"] == "class"
    assert s["steps"] == 3 and s["quiz_questions"] == 2 and s["checked_steps"] == 3


def test_the_sample_installs_from_its_folder(tmp_path, monkeypatch):
    import shutil

    data = tmp_path / "data"
    monkeypatch.setattr(packages, "DATA_DIR", data)
    shutil.copytree(EXAMPLES / "first-lab", tmp_path / "first-lab")
    r = packages.install_folder(tmp_path / "first-lab")
    assert r["ok"], r["errors"]
    assert (data / "exercises" / "first-lab" / "teacher.yaml").is_file()

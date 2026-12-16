"""The chat page names its style and script files with a version (backend/main.py), so a
browser that kept an older one loads the new one. In a process of its own: the chat is
part of the server only when STUDENT_CHAT_PATH is set at import."""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGE = """
from fastapi.testclient import TestClient
from backend.main import app
tc = TestClient(app)
page = tc.get("/chat/").text
print(page)
import re
for address in re.findall(r'"(/chat/public/reins-chat[^"]+)"', page):
    print("GOT", tc.get(address).status_code)
"""


def test_the_chat_page_names_the_version_of_its_files():
    pytest.importorskip("chainlit")
    env = {**os.environ, "STUDENT_CHAT_PATH": "/chat", "DB_PATH": os.path.join(tempfile.mkdtemp(), "test.db"),
           "CHAINLIT_AUTH_SECRET": "chat-files-version-test-secret-32-chars"}
    r = subprocess.run([sys.executable, "-c", PAGE], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    for name in ("reins-chat.css", "reins-chat.js"):
        version = hashlib.sha256((ROOT / "public" / name).read_bytes()).hexdigest()[:12]
        assert f'"/chat/public/{name}?v={version}"' in r.stdout, name
    assert re.findall(r"GOT (\d+)", r.stdout) == ["200", "200"]

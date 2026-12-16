"""English inside a Hebrew line keeps its place (backend/switches.py, mixed_text).

The browser orders a line that mixes the two by each character's own direction,
so signs at the edge of an English run ("C++", "docker run -p 8080:80", "v1.2")
and two runs with a dash or a slash between them can land on the wrong side.
Wrapping each run in the Unicode isolates LRI … PDI settles it: the run is laid
out left to right on its own, and the Hebrew around it stays right to left.

Only what is shown is changed, never what is recorded or sent to the tutor. Code
(in backticks or a code block) is left alone: the page already isolates it, and
a command copied from it must hold nothing invisible. So are links and addresses,
and lines with no Hebrew.
"""
import re

LRI, PDI = "⁦", "⁩"

_HEBREW = re.compile(r"[֐-׿]")
_FENCE = re.compile(r"^\s*(```|~~~)")
# Kept as they are: inline code, links and images with their address, bare addresses, HTML tags.
_KEEP = re.compile(r"(`+[^`]*`+|!?\[[^\]]*\]\([^)]*\)|<[^>]*>|https?://\S+|[⁦-⁩][^⁩]*⁩)")
# A run: Latin words, and numbers and signs between or after them.
_RUN = re.compile(r"(?:--?)?[A-Za-z][\w+#.:/@%&='’-]*(?:[ ]+(?:[-+&=/→]+[ ]+)?(?:--?)?[A-Za-z0-9][\w+#.:/@%&='’-]*)*")
# Signs that close a sentence or Markdown emphasis, not the run.
_TAIL = re.compile(r"[._:,'’=&/-]+$")


def _wrap(m: re.Match) -> str:
    run = m.group(0)
    end = _TAIL.search(run)
    tail = end.group(0) if end else ""
    body = run[: len(run) - len(tail)]
    return f"{LRI}{body}{PDI}{tail}" if body else run


def isolate(text: str) -> str:
    """`text` (Markdown) with every English run inside a Hebrew line isolated."""
    if not text or not _HEBREW.search(text):
        return text
    out, fenced = [], False
    for line in text.split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and _HEBREW.search(line):
            parts = _KEEP.split(line)
            line = "".join(p if i % 2 else _RUN.sub(_wrap, p) for i, p in enumerate(parts))
        out.append(line)
    return "\n".join(out)

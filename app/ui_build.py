"""Does the web page need building? Used by build_ui.bat, so an update of the code also updates the page.

python -m app.ui_build          exit code 1 when web/out is missing or was built from other source files
python -m app.ui_build --mark   remember that web/out was built from the current files
"""

import hashlib
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
SOURCES = ("app", "components", "lib", "public", "package-lock.json", "next.config.mjs", "tailwind.config.ts", "tsconfig.json")


def fingerprint(web: Path = WEB) -> str:
    h = hashlib.sha256()
    for name in SOURCES:
        p = web / name
        for f in sorted(x for x in (p.rglob("*") if p.is_dir() else [p]) if x.is_file()):
            h.update(f.relative_to(web).as_posix().encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def is_current(web: Path = WEB) -> bool:
    mark = web / "out" / ".built-from"
    return (web / "out" / "index.html").is_file() and mark.is_file() and mark.read_text().strip() == fingerprint(web)


if __name__ == "__main__":
    if "--mark" in sys.argv:
        if (WEB / "out" / "index.html").is_file():
            (WEB / "out" / ".built-from").write_text(fingerprint())
    else:
        sys.exit(0 if is_current() else 1)

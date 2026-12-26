"""Self-test for your own PC: checks each feature and prints PASS / FAIL / SKIP with a hint for every failure.

Run it with selftest.bat (Windows), or:  python -m app.selftest
  --offline   skip the checks that use the internet (Gemini, weather)
  --ci        for GitHub Actions: offline, no running server expected

Safe by design: it never sends mail or messages, never schedules a shutdown, keeps your clipboard and volume as they
were, deletes the screenshot it takes, and only opens Notepad when no Notepad window is already open (closing it then
cannot lose your work). Your memory, notes and profile are not changed: memory is tested on a temporary copy.
"""

import argparse
import os
import platform
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS: list[tuple[str, str, str]] = []
IS_WINDOWS = platform.system() == "Windows"


class Skip(Exception):
    pass


CHECKS: list[tuple[str, object]] = []


def check(name: str):
    """Register a check. It returns a detail (PASS), raises Skip (SKIP) or fails (FAIL, with its message as the hint)."""
    def reg(fn):
        CHECKS.append((name, fn))
        return fn
    return reg


def run_check(name: str, fn, opts: dict) -> str:
    import inspect
    t = time.time()
    try:
        params = inspect.signature(fn).parameters
        detail = fn(**{k: v for k, v in opts.items() if k in params}) or ""
        status = "PASS"
    except Skip as e:
        status, detail = "SKIP", str(e)
    except AssertionError as e:
        status, detail = "FAIL", str(e) or "check failed"
    except Exception as e:  # a crash in one check must not stop the others
        status, detail = "FAIL", f"{type(e).__name__}: {e}"
        if os.getenv("SELFTEST_DEBUG"):
            traceback.print_exc()
    RESULTS.append((status, name, str(detail)[:300]))
    print(f"[{status}] {name}" + (f"  -  {detail}" if detail else "") + f"  ({time.time() - t:.1f}s)", flush=True)
    return status


def need_windows():
    if not IS_WINDOWS:
        raise Skip("Windows only")


# ------------------------------------------------------------------ setup

@check("Python 3.10 or newer")
def c_python():
    assert sys.version_info >= (3, 10), f"Python {platform.python_version()} is too old. Install 3.12 from python.org."
    return platform.python_version()


@check("Required packages are installed")
def c_packages():
    import importlib
    names = ["fastapi", "uvicorn", "dotenv", "google.genai", "httpx", "psutil", "PIL", "pyperclip"]
    if IS_WINDOWS:
        names += ["pyautogui", "pycaw", "comtypes"]
    missing = []
    for n in names:
        try:
            importlib.import_module(n)
        except Exception:
            missing.append(n)
    assert not missing, "Missing: " + ", ".join(missing) + ". Run: pip install -r requirements.txt"
    return f"{len(names)} packages"


@check(".env file and Gemini key")
def c_env(ci: bool):
    if not (ROOT / ".env").exists():
        if ci:
            raise Skip("no .env on CI")
        raise AssertionError("No .env file. Run run.bat once: it creates .env from .env.example.")
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    router = os.getenv("LLM_ROUTER_URL", "").strip()
    assert key and "paste" not in key.lower() or router, "GEMINI_API_KEY is empty in .env. Get a free key at aistudio.google.com."
    return "Gemini key set" if key else "AI router set"


@check("Web UI is built")
def c_ui(ci: bool):
    if not (ROOT / "web" / "out" / "index.html").exists():
        if ci:
            raise Skip("UI is built in the web job on CI")
        raise AssertionError("web/out is missing. Run build_ui.bat (needs Node.js 20.9+).")
    return "web/out/index.html"


# ------------------------------------------------------------------ AI and server

@check("Gemini answers (one tiny request)")
def c_gemini(offline: bool):
    if offline:
        raise Skip("offline mode")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise Skip("no Gemini key")
    from google import genai
    model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-flash-latest"
    r = genai.Client(api_key=key).models.generate_content(model=model, contents="Reply with just: OK")
    text = (r.text or "").strip()
    assert text, f"{model} gave an empty answer"
    return f"{model}: {text[:20]}"


@check("Agent server is running on port 8000")
def c_server(ci: bool):
    if ci:
        raise Skip("CI")
    import httpx
    try:
        r = httpx.get("http://127.0.0.1:8000/api/ping", timeout=3)
    except httpx.HTTPError:
        raise Skip("not running. Start run.bat, then run this again to check the server too.")
    assert r.status_code == 200, f"/api/ping answered {r.status_code}"
    cfg = httpx.get("http://127.0.0.1:8000/api/config", timeout=5).json()
    return "model: " + str(cfg.get("model", "?"))


@check("Gemini CLI (Gemini Pro helper)")
def c_gemini_cli():
    from . import gemini_cli
    st = gemini_cli.status()
    if not st["enabled"]:
        raise Skip("off (set GEMINI_CLI=1 in .env to use your Gemini Pro subscription)")
    assert st["installed"], "GEMINI_CLI=1 but 'gemini' is not on PATH. Run: npm install -g @google/gemini-cli, then 'gemini' once to sign in."
    return "installed"


# ------------------------------------------------------------------ memory and daily tools

@check("Memory: remember, list, forget (on a temporary copy)")
def c_memory():
    from . import memory_tools as mem
    real = mem.DATA_FILE
    with tempfile.TemporaryDirectory() as d:
        mem.DATA_FILE = Path(d) / "memory.json"
        try:
            mem.remember_fact("selftest likes masala chai")
            assert "masala chai" in mem.list_facts(), "fact was not saved"
            assert "Forgot" in mem.forget_fact("masala chai"), "fact was not forgotten"
            mem.add_todo("selftest task")
            assert "Removed" in mem.delete_todo(1), "to-do was not deleted"
        finally:
            mem.DATA_FILE = real
    return "ok"


@check("Weather (Open-Meteo)")
def c_weather(offline: bool):
    if offline:
        raise Skip("offline mode")
    from . import daily_tools
    city = daily_tools.profile_value("city") or "Delhi"
    out = daily_tools.get_weather(city)
    assert "°C" in out, out[:160]
    return out[:90]


@check("Clipboard copy and read (your clipboard is restored)")
def c_clipboard():
    import pyperclip
    try:
        old = pyperclip.paste()
    except Exception as e:
        raise Skip(f"no clipboard here ({type(e).__name__})")
    try:
        pyperclip.copy("my-agent selftest 123")
        from . import daily_tools
        assert "my-agent selftest 123" in daily_tools.read_clipboard(), "read_clipboard did not see the copied text"
    finally:
        pyperclip.copy(old or "")
    return "ok"


@check("System status (battery, CPU, RAM)")
def c_status():
    from . import pc_tools
    out = pc_tools.system_status()
    assert "CPU" in out and "RAM" in out, out
    return out


# ------------------------------------------------------------------ PC control (Windows)

@check("Start Menu apps are found")
def c_start_menu():
    need_windows()
    from . import pc_tools
    items = pc_tools._start_menu_shortcuts()
    assert items, "No Start Menu shortcuts found, so 'open <app>' only works for built-in names."
    first = items[0].stem
    assert pc_tools.best_shortcut(first) is not None, f"could not match '{first}'"
    return f"{len(items)} shortcuts"


@check("Open and close Notepad")
def c_notepad():
    need_windows()
    import psutil
    from . import pc_tools

    def running():
        return [p for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() == "notepad.exe"]

    if running():
        raise Skip("Notepad is already open. Close it (save your work) and run again to test opening/closing apps.")
    out = pc_tools.open_app("notepad")
    assert out.startswith("Opened"), out
    for _ in range(20):
        if running():
            break
        time.sleep(0.5)
    assert running(), "Notepad did not start"
    out = pc_tools.close_app("notepad")
    assert out.startswith("Closed"), out
    for _ in range(10):
        if not running():
            break
        time.sleep(0.5)
    assert not running(), "Notepad is still running"
    return "opened and closed"


@check("An unknown app is refused politely")
def c_unknown_app():
    need_windows()
    from . import pc_tools
    out = pc_tools.open_app("zz no such app 98765")
    assert "do not know" in out, out
    return "ok"


@check("File search finds a new file")
def c_files():
    from . import pc_tools
    real_roots, real_env = pc_tools.SEARCH_ROOTS, os.environ.get("FILE_ROOTS")
    with tempfile.TemporaryDirectory() as d:
        docs = Path(d) / "Documents"
        docs.mkdir()
        (docs / "selftest_invoice_march.pdf").write_bytes(b"%PDF-1.4 selftest")
        pc_tools.SEARCH_ROOTS, os.environ["FILE_ROOTS"] = [docs], str(d)
        try:
            out = pc_tools.search_files("invoice march", file_type="pdf")
            assert "selftest_invoice_march.pdf" in out, out[:200]
            assert "selftest_invoice_march.pdf" in pc_tools.recent_files(1), "recent_files missed it"
        finally:
            pc_tools.SEARCH_ROOTS = real_roots
            if real_env is None:
                os.environ.pop("FILE_ROOTS", None)
            else:
                os.environ["FILE_ROOTS"] = real_env
    real = pc_tools.recent_files(7)  # your real folders: must answer, whatever it finds
    return "ok; your folders: " + real.splitlines()[0][:70]


@check("Screenshot (the test picture is deleted)")
def c_screenshot():
    from . import pc_tools
    real = pc_tools.SCREENSHOT_DIR
    with tempfile.TemporaryDirectory() as d:
        pc_tools.SCREENSHOT_DIR = Path(d)
        try:
            out = pc_tools.take_screenshot()
            if not IS_WINDOWS and "Could not" in out:
                raise Skip("no screen here")
            assert out.startswith("Screenshot saved"), out
            assert any(Path(d).glob("*.png")), "no picture was written"
        finally:
            pc_tools.SCREENSHOT_DIR = real
    return "ok"


@check("Volume control works (volume is left unchanged)")
def c_volume():
    need_windows()
    try:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        iface = AudioUtilities.GetSpeakers().Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        vol = cast(iface, POINTER(IAudioEndpointVolume))
        level = round(vol.GetMasterVolumeLevelScalar() * 100)
    except Exception as e:
        if os.getenv("CI"):
            raise Skip(f"no sound device on CI ({type(e).__name__})")
        raise AssertionError(f"No speaker found or pycaw failed ({type(e).__name__}). Is a sound device enabled?")
    from . import pc_tools
    out = pc_tools.set_volume(level)  # same level: nothing changes for you
    assert out.startswith("Volume set"), out
    return f"at {level}%"


@check("Shutdown timer can be cancelled (shutdown /a, nothing is scheduled)")
def c_shutdown_cancel():
    need_windows()
    from . import pc_tools
    out = pc_tools.power_timer("cancel")
    assert "Cancelled" in out or "no shutdown" in out, out
    return out


@check("Browser automation (Playwright Chromium)")
def c_playwright(ci: bool):
    if ci:
        raise Skip("CI")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Skip("Playwright is not installed (only needed for booking and shopping). Run setup_features.bat.")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            b.close()
    except Exception as e:
        raise AssertionError(f"Chromium did not start ({type(e).__name__}). Run: python -m playwright install chromium")
    return "Chromium starts"


@check("Google (Gmail and Calendar) connected")
def c_google():
    from . import google_tools
    if not google_tools.is_connected():
        raise Skip("not connected (optional). Run setup_google.bat to use Gmail and Calendar.")
    return "connected"


# ------------------------------------------------------------------ run

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--ci", action="store_true")
    a = ap.parse_args(argv)
    offline = a.offline or a.ci
    RESULTS.clear()
    print(f"My_Agent self-test on {platform.system()} {platform.release()}, Python {platform.python_version()}\n", flush=True)
    os.chdir(ROOT)
    opts = {"offline": offline, "ci": a.ci}
    for name, fn in CHECKS:
        run_check(name, fn, opts)
    n = {s: sum(1 for r in RESULTS if r[0] == s) for s in ("PASS", "FAIL", "SKIP")}
    print(f"\n{n['PASS']} passed, {n['FAIL']} failed, {n['SKIP']} skipped")
    report = ROOT / "data" / "selftest_report.txt"
    try:
        report.parent.mkdir(exist_ok=True)
        report.write_text("\n".join(f"{s}\t{name}\t{d}" for s, name, d in RESULTS) + "\n", encoding="utf-8")
        print(f"Report saved: {report}")
    except OSError:
        pass
    if n["FAIL"]:
        print("Fix the FAIL lines above (each has a hint), then run the self-test again.")
    return 1 if n["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())

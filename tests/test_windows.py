"""Real Windows checks (run on the GitHub Actions Windows runner, skipped elsewhere): open and close Notepad,
Start Menu search, file search, screenshot, and a shutdown timer that is scheduled and cancelled with shutdown /a."""

import os
import platform
import time

import psutil
import pytest

from app import pc_tools, selftest

pytestmark = pytest.mark.skipif(platform.system() != "Windows", reason="Windows only")
ON_CI = bool(os.getenv("CI"))


def _notepads():
    return [p for p in psutil.process_iter(["name"]) if (p.info.get("name") or "").lower() == "notepad.exe"]


def _wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.3)
    return cond()


@pytest.mark.skipif(not ON_CI, reason="closes every Notepad window: CI only (selftest.bat checks this safely on your PC)")
def test_open_and_close_notepad():
    assert pc_tools.open_app("notepad").startswith("Opened")
    assert _wait(lambda: _notepads()), "Notepad did not start"
    assert pc_tools.close_app("notepad").startswith("Closed")
    assert _wait(lambda: not _notepads()), "Notepad is still running"
    assert pc_tools.close_app("notepad") == "notepad was not running."


def test_start_menu_search():
    items = pc_tools._start_menu_shortcuts()
    assert items, "no Start Menu shortcuts"
    stem = items[0].stem
    assert pc_tools.best_shortcut(stem).stem == stem
    assert "do not know" in pc_tools.open_app("zz no such app 98765")


def test_protected_process_is_never_closed():
    assert "protected" in pc_tools.close_app("explorer")
    assert any((p.info.get("name") or "").lower() == "explorer.exe" for p in psutil.process_iter(["name"])) or ON_CI


def test_file_search_on_windows_paths(tmp_path, monkeypatch):
    docs = tmp_path / "Documents" / "Office Work"
    docs.mkdir(parents=True)
    (docs / "Invoice March 2026.pdf").write_bytes(b"%PDF-1.4")
    (docs / "notes.txt").write_text("x")
    monkeypatch.setattr(pc_tools, "SEARCH_ROOTS", [tmp_path / "Documents"])
    monkeypatch.setenv("FILE_ROOTS", str(tmp_path))
    out = pc_tools.search_files("invoice march", file_type="pdf")
    assert "Invoice March 2026.pdf" in out and "notes.txt" not in out
    assert "Invoice March 2026.pdf" in pc_tools.recent_files(1)
    assert pc_tools.safe_path(docs / "Invoice March 2026.pdf") is not None
    assert pc_tools.safe_path("C:\\Windows\\System32\\drivers\\etc\\hosts") is None


def test_screenshot(tmp_path, monkeypatch):
    monkeypatch.setattr(pc_tools, "SCREENSHOT_DIR", tmp_path)
    out = pc_tools.take_screenshot()
    assert out.startswith("Screenshot saved"), out
    assert list(tmp_path.glob("*.png"))


def test_shutdown_cancel_with_nothing_pending():
    out = pc_tools.power_timer("cancel")
    assert "Cancelled" in out or "no shutdown" in out


@pytest.mark.skipif(not ON_CI, reason="schedules a real shutdown (cancelled at once): CI only")
def test_shutdown_timer_is_scheduled_and_cancelled():
    try:
        out = pc_tools.power_timer("shutdown", 600)
        assert "in 600 minutes" in out, out
    finally:
        cancelled = pc_tools.power_timer("cancel")
    assert cancelled.startswith("Cancelled"), cancelled


def test_system_status_and_settings_names():
    assert "CPU" in pc_tools.system_status()
    assert "wifi" in pc_tools.SETTINGS_PAGES


def test_selftest_runs_clean_on_ci():
    assert selftest.main(["--ci"]) == 0, [r for r in selftest.RESULTS if r[0] == "FAIL"]

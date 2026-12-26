"""PC control tools for Windows: apps, files, system controls, typing.

Every function returns a short string the AI reads back to the user.
Windows-only libraries are imported lazily so the server still starts on other OSes.
"""

import os
import platform
import re
import subprocess
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil

_ODD_CHARS = re.compile(r'[&|<>^"%`\r\n;]')  # never part of an app name; a sign of a smuggled command
IS_WINDOWS = platform.system() == "Windows"
HOME = Path.home()
SCREENSHOT_DIR = HOME / "Pictures" / "MyAgent Screenshots"

# Common app names (Hinglish/English) -> Windows command or exe
APP_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "browser": "chrome",
    "edge": "msedge", "microsoft edge": "msedge",
    "notepad": "notepad", "calculator": "calc", "calc": "calc",
    "paint": "mspaint", "file explorer": "explorer", "explorer": "explorer",
    "files": "explorer", "settings": "ms-settings:", "cmd": "cmd",
    "command prompt": "cmd", "powershell": "powershell", "task manager": "taskmgr",
    "vs code": "code", "vscode": "code", "visual studio code": "code",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "spotify": "spotify", "whatsapp": "whatsapp:", "camera": "microsoft.windows.camera:",
    "kamera": "microsoft.windows.camera:", "calender": "outlookcal:", "calendar app": "outlookcal:",
    "mail app": "outlookmail:", "photos": "ms-photos:", "photo": "ms-photos:", "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:", "clock": "ms-clock:", "alarm": "ms-clock:", "snipping tool": "ms-screenclip:",
    "control panel": "control", "teams": "msteams:", "notes": "notepad", "terminal": "wt", "windows terminal": "wt",
}
# Words people add around an app name: "chrome browser kholo", "VS Code app", "मेरा notepad"
_APP_FILLER = re.compile(r"\b(app|application|program|software|open|kholo|khol|do|karo|please|plz|the|my|mera|meri)\b")

# Process names used when closing apps
PROCESS_ALIASES = {
    "chrome": "chrome.exe", "google chrome": "chrome.exe", "browser": "chrome.exe",
    "edge": "msedge.exe", "notepad": "notepad.exe", "calculator": "CalculatorApp.exe",
    "vs code": "Code.exe", "vscode": "Code.exe", "spotify": "Spotify.exe",
    "word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE",
    "paint": "mspaint.exe", "whatsapp": "WhatsApp.exe", "task manager": "Taskmgr.exe",
}

SEARCH_ROOTS = [HOME / "Desktop", HOME / "Documents", HOME / "Downloads",
                HOME / "Pictures", HOME / "Videos", HOME / "Music", HOME / "OneDrive"]

# Never terminate these, even if the model asks.
PROTECTED_PROCESSES = {"system", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
                       "smss.exe", "explorer.exe", "svchost.exe", "dwm.exe", "python.exe", "pythonw.exe"}
SECRET_NAMES = {"secrets", "appdata", "application data", "local settings", "cookies", ".ssh", ".aws", ".azure", ".gnupg",
                ".kube", ".docker", ".config", ".claude", ".codex", ".gemini", ".git", ".git-credentials", ".netrc", ".npmrc",
                ".pypirc", "web_profile", "wa_profile", "chrome-workers", "$recycle.bin", "system volume information",
                "login data", "id_rsa", "id_ed25519"}
SECRET_EXT = (".pem", ".key", ".pfx", ".p12", ".kdbx", ".ovpn", ".ppk")
SECRET_FILE = re.compile(r"(credentials|token|auth_tokens|client_secret|.*service[-_ ]?account).*\.json|ntuser\..*")
# Opening one of these runs code, which the agent must never do on its own.
PROGRAM_EXT = (".exe", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".msp",
               ".msc", ".scr", ".lnk", ".com", ".reg", ".hta", ".jar", ".py", ".pyw", ".cpl", ".pif", ".scf", ".url",
               ".application", ".appref-ms", ".chm", ".inf", ".sh")
MAX_TYPE_CHARS = 2000
ALLOWED_KEYS = {"ctrl", "shift", "alt", "win", "enter", "esc", "tab", "space", "backspace", "delete", "up", "down",
                "left", "right", "home", "end", "pageup", "pagedown", "volumemute", "volumeup", "volumedown",
                *[f"f{i}" for i in range(1, 13)], *"abcdefghijklmnopqrstuvwxyz0123456789"}


def allowed_roots() -> list[Path]:
    """Folders the agent may list, search or open. Extra roots: FILE_ROOTS=path1;path2 (Integrations page or .env)."""
    roots = [r for r in SEARCH_ROOTS]
    for extra in os.getenv("FILE_ROOTS", "").split(os.pathsep if os.pathsep != ":" else ";"):
        if extra.strip():
            roots.append(Path(extra.strip()).expanduser())
    out = []
    for r in roots:
        try:
            out.append(r.resolve())
        except OSError:
            pass
    return out


def safe_path(path: str | Path) -> Path | None:
    """Resolve symlinks and return the path only if it lies inside an allowed root, else None."""
    try:
        p = Path(str(path)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if any(_is_browser_profile(d) for d in (p, *p.parents)):
        return None
    # Every allowed folder that contains the path gets a say: the private part must not hide behind a wider folder.
    inside = [root for root in allowed_roots() if (p == root or root in p.parents) and not _is_secret(root.name)]
    if not inside or any(_is_secret(part) for root in inside for part in p.relative_to(root).parts):
        return None
    return p


def _is_secret(name: str) -> bool:
    """Passwords, keys, sign-ins and app data stay out of reach even inside an allowed folder."""
    n = name.lower()
    if n.startswith(".env"):
        return n != ".env.example"
    return (n in SECRET_NAMES or n.endswith(SECRET_EXT) or "password" in n or "passwd" in n
            or bool(SECRET_FILE.fullmatch(n)))


def _is_browser_profile(folder: Path) -> bool:
    """Chrome / Edge profiles hold cookies and saved logins, wherever they are kept."""
    try:
        return (folder / "Local State").is_file()
    except OSError:
        return False


def _not_allowed(what: str) -> str:
    roots = "; ".join(str(r) for r in allowed_roots() if r.is_dir())
    return (f"{what} is outside the folders I am allowed to use. Allowed now: {roots}. "
            "The user can add a folder under Integrations, 'Folders the agent can see'.")


_SHORTCUTS: dict = {"at": 0.0, "items": []}


def _start_menu_shortcuts():
    """Start Menu shortcuts (cached for 10 minutes: walking these folders on every request is slow)."""
    if time.time() - _SHORTCUTS["at"] > 600:
        dirs = [Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("APPDATA", str(HOME))) / "Microsoft/Windows/Start Menu/Programs"]
        items = []
        for d in dirs:
            if d.exists():
                items += [p for p in d.rglob("*.lnk") if not re.search(r"uninstall|readme|help|website", p.stem, re.I)]
        _SHORTCUTS.update(at=time.time(), items=items)
    return _SHORTCUTS["items"]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", text.lower()).strip()


def _app_score(name: str, stem: str) -> float:
    """How well a shortcut name matches what the user said: exact > starts with > all words > initials ("vsc")."""
    n, s = _norm(name), _norm(stem)
    if not n or not s:
        return 0
    if n == s:
        return 100
    if s.startswith(n):
        return 80 - len(s) / 10
    words = n.split()
    if all(w in s for w in words):
        return 60 - len(s) / 10
    initials = "".join(w[0] for w in s.split())
    if len(n) >= 2 and n.replace(" ", "") == initials:
        return 50
    return 0


def best_shortcut(name: str):
    scored = [(score, lnk) for lnk in _start_menu_shortcuts() if (score := _app_score(name, lnk.stem)) > 0]
    return max(scored, key=lambda x: x[0])[1] if scored else None


# ---------------- Apps ----------------

def open_app(app_name: str) -> str:
    """Open/launch any installed application on the user's Windows PC by name, e.g. 'chrome', 'notepad', 'vs code',
    'spotify', 'photos', 'settings'. Any app with a Start Menu entry works.

    Args:
        app_name: Name of the app to open, as the user said it.
    """
    if _ODD_CHARS.search(app_name):
        return "I do not know an app with that name: it has characters that do not belong in an app name."
    if not IS_WINDOWS:
        return f"(Demo) '{app_name}' would open on Windows. This PC is not running Windows."
    name = app_name.lower().strip()[:80]
    if name not in APP_ALIASES:
        name = " ".join(_APP_FILLER.sub(" ", name).split()) or name
    target = APP_ALIASES.get(name)
    try:
        if target:
            if target.endswith(":"):
                os.startfile(target)
            else:  # fixed allow-listed command, argument list, no shell
                subprocess.Popen(["cmd", "/c", "start", "", target])
            return f"Opened {app_name}."
        # Only apps with a Start Menu shortcut can be opened by free-form name
        lnk = best_shortcut(name)
        if lnk:
            os.startfile(str(lnk))
            return f"Opened {lnk.stem}."
        return f"I do not know an app called '{app_name}': it is not in the Start Menu. Is it installed?"
    except Exception as e:
        return f"Could not open {app_name}: {e}"


def close_app(app_name: str) -> str:
    """Close a running application on the PC (needs user confirmation).

    Args:
        app_name: Name of the app to close, e.g. 'chrome', 'notepad'.
    """
    if _ODD_CHARS.search(app_name):
        return "I do not know an app with that name: it has characters that do not belong in an app name."
    name = app_name.lower().strip()
    proc_name = PROCESS_ALIASES.get(name, name if name.endswith(".exe") else name + ".exe").lower()
    closed = 0
    if proc_name in PROTECTED_PROCESSES:
        return f"{app_name} is a protected system process, so I will not close it."
    for p in psutil.process_iter(["name"]):
        pname = (p.info.get("name") or "").lower()
        if pname == proc_name and pname not in PROTECTED_PROCESSES:
            try:
                p.terminate()
                closed += 1
            except Exception:
                pass
    return f"Closed {app_name} ({closed} process)." if closed else f"{app_name} was not running."


def list_running_apps() -> str:
    """List the main apps currently running on the PC."""
    names = sorted({(p.info.get("name") or "") for p in psutil.process_iter(["name"])
                    if p.info.get("name") and not p.info["name"].lower().startswith(("svchost", "system", "runtime"))})
    return "Chal rahe apps: " + ", ".join(names[:60])


# ---------------- Files ----------------

FILE_TYPES = {
    "pdf": (".pdf",), "doc": (".doc", ".docx", ".odt", ".rtf", ".txt", ".md"), "sheet": (".xls", ".xlsx", ".csv", ".ods"),
    "slides": (".ppt", ".pptx", ".odp"), "image": (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm"), "audio": (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"),
    "zip": (".zip", ".rar", ".7z", ".tar", ".gz"), "folder": (),
}
_TYPE_WORDS = {"pdf": "pdf", "photo": "image", "photos": "image", "image": "image", "images": "image", "pic": "image",
               "video": "video", "videos": "video", "song": "audio", "songs": "audio", "audio": "audio", "excel": "sheet",
               "sheet": "sheet", "ppt": "slides", "presentation": "slides", "word": "doc", "document": "doc",
               "documents": "doc", "zip": "zip", "folder": "folder"}


def _name_match(q_words: list[str], name: str) -> int:
    """0 = no match. Every word of the query must appear in the name, ignoring case, spaces, '_' '-' and '.'.
    "om resume" finds "Resume_Om_2026.pdf"; a name that starts with the query scores higher."""
    n = _norm(name)
    joined = n.replace(" ", "")
    if not all(w in n or w in joined for w in q_words):
        return 0
    return 3 if n.startswith(" ".join(q_words)) else 2 if " ".join(q_words) in n else 1


def _walk(max_seconds: float = 8):
    """Yield (DirEntry, is_dir) level by level across all allowed folders, skipping secrets and app folders."""
    start = time.time()
    queue = deque(dict.fromkeys(str(r) for r in allowed_roots() if r.is_dir()))
    seen = set(queue)
    while queue and time.time() - start < max_seconds:
        folder = queue.popleft()
        try:
            if _is_browser_profile(Path(folder)):
                continue
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            if _is_secret(e.name):
                continue
            try:
                is_dir = e.is_dir(follow_symlinks=False) and not os.path.islink(e.path)
            except OSError:
                continue
            yield e, is_dir
            if is_dir and e.path not in seen and not e.name.startswith((".", "$")) and e.name not in ("node_modules", "__pycache__"):
                seen.add(e.path)
                queue.append(e.path)


def search_files(query: str, max_results: int = 10, file_type: str = "") -> str:
    """Search file and folder names in the user's allowed folders (Desktop, Documents, Downloads, Pictures, Videos, Music,
    OneDrive and any folder the user added). Word order, case, '_' and '-' do not matter: "om resume" finds Resume_Om.pdf.
    Newest matches come first.

    Args:
        query: Words from the file or folder name. Can be empty when file_type is given.
        max_results: Max matches to return.
        file_type: Optional: pdf, doc, sheet, slides, image, video, audio, zip or folder.
    """
    words = _norm(query[:100]).split()
    ftype = (file_type or "").lower().strip()
    if not ftype:  # "resume pdf" -> words ["resume"], type pdf
        for w in list(words):
            if w in _TYPE_WORDS and len(words) > 1:
                ftype = _TYPE_WORDS[w]
                words.remove(w)
                break
    ftype = _TYPE_WORDS.get(ftype, ftype)
    if not words and ftype not in FILE_TYPES:
        return "Tell me part of the file name or a file type (pdf, image, video...)."
    max_results = max(1, min(int(max_results), 30))
    found: list[tuple[int, float, str, bool]] = []
    roots = [str(r) for r in allowed_roots() if r.is_dir()]
    found += [(_name_match(words, os.path.basename(r)), 0.0, r, True) for r in roots if words and _name_match(words, os.path.basename(r))]
    for e, is_dir in _walk():
        if ftype == "folder" and not is_dir or ftype in FILE_TYPES and ftype != "folder" and (is_dir or not e.name.lower().endswith(FILE_TYPES[ftype])):
            continue
        score = _name_match(words, e.name) if words else 1
        if score:
            try:
                mtime = e.stat(follow_symlinks=False).st_mtime
            except OSError:
                mtime = 0.0
            found.append((score, mtime, e.path, is_dir))
            if len(found) >= max_results * 6:
                break
    if not found:
        return (f"No file named '{query}' was found in: " + "; ".join(roots)
                + ". Other folders can be added under Integrations, 'Folders the agent can see'.")
    found.sort(key=lambda f: (f[0], f[1]), reverse=True)
    lines = [("[DIR] " if d else "") + path + (f"  ({datetime.fromtimestamp(m):%d %b %Y})" if m else "") for _, m, path, d in found[:max_results]]
    return "Mili files (best and newest first):\n" + "\n".join(lines)


def recent_files(days: int = 7, file_type: str = "", max_results: int = 10) -> str:
    """Files changed or downloaded recently in the allowed folders, newest first ("abhi download hui file kholo",
    "kal wali PDF", "last photo").

    Args:
        days: How many days back to look (1-90).
        file_type: Optional: pdf, doc, sheet, slides, image, video, audio or zip.
        max_results: Max files to return.
    """
    cutoff = time.time() - max(1, min(int(days), 90)) * 86400
    ftype = _TYPE_WORDS.get((file_type or "").lower().strip(), (file_type or "").lower().strip())
    exts = FILE_TYPES.get(ftype)
    hits = []
    for e, is_dir in _walk():
        if is_dir or exts and not e.name.lower().endswith(exts):
            continue
        try:
            m = e.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        if m >= cutoff:
            hits.append((m, e.path))
    if not hits:
        return f"No {ftype + ' ' if ftype else ''}files changed in the last {days} days in the allowed folders."
    hits.sort(reverse=True)
    return "Recent files (newest first):\n" + "\n".join(f"{p}  ({datetime.fromtimestamp(m):%d %b %I:%M %p})"
                                                         for m, p in hits[:max(1, min(int(max_results), 30))])


def open_file(path: str) -> str:
    """Open a file or folder with its default app. Use the full path from search_files.

    Args:
        path: Full path of the file or folder.
    """
    p = safe_path(path)
    if p is None:
        return _not_allowed("That path")
    if not p.exists():
        return f"This path does not exist: {path}"
    if p.is_file() and p.name.lower().rstrip(". ").endswith(PROGRAM_EXT):
        return "Program and script files are not opened by the agent. The user can open it from File Explorer."
    if not IS_WINDOWS:
        return f"(Demo) {p} Windows par khulta."
    os.startfile(str(p))
    return f"Opened {p.name}."


def list_folder(folder: str = "Downloads") -> str:
    """List what is inside a folder. Accepts 'Desktop', 'Downloads', 'Documents', the name of an added folder, or a full path.

    Args:
        folder: Folder name or full path.
    """
    p = Path(folder).expanduser()
    if not p.is_absolute():
        # in the home folder, inside an allowed folder (OneDrive\Desktop) or an added folder with that name
        roots = allowed_roots()
        options = [HOME / folder, *(r / folder for r in roots), *(r for r in roots if r.name.lower() == folder.strip().lower())]
        existing = [o for o in options if o.is_dir()]
        # a folder with the same name in the home folder must not shadow one the agent is allowed to use
        p = next((o for o in existing if safe_path(o)), existing[0] if existing else HOME / folder)
    p = safe_path(p)
    if p is None:
        return _not_allowed("That folder")
    if not p.is_dir():
        return f"Folder not found: {folder}"
    items = sorted((i for i in p.iterdir() if not _is_secret(i.name)), key=lambda x: x.stat().st_mtime, reverse=True)[:40]
    return f"{p} mein (latest pehle):\n" + "\n".join(("[DIR] " if i.is_dir() else "") + i.name for i in items)


# ---------------- System ----------------

def set_volume(level: int) -> str:
    """Set the PC master volume, 0 to 100.

    Args:
        level: Volume percentage 0-100.
    """
    level = max(0, min(100, int(level)))
    if not IS_WINDOWS:
        return f"(Demo) Volume {level}% hota."
    try:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        dev = AudioUtilities.GetSpeakers()
        iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        vol = cast(iface, POINTER(IAudioEndpointVolume))
        vol.SetMasterVolumeLevelScalar(level / 100, None)
        return f"Volume set to {level}%."
    except Exception as e:
        return f"Could not set the volume: {e}"


def mute_volume(mute: bool = True) -> str:
    """Mute or unmute the PC sound.

    Args:
        mute: True to mute, False to unmute.
    """
    if not IS_WINDOWS:
        return "(Demo) mute toggle."
    import pyautogui
    pyautogui.press("volumemute")
    return "Mute setting changed."


def take_screenshot() -> str:
    """Take a screenshot of the PC screen and save it in Pictures/MyAgent Screenshots."""
    try:
        from PIL import ImageGrab
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / f"screenshot_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
        ImageGrab.grab().save(path)
        return f"Screenshot saved: {path}"
    except (Exception, SystemExit) as e:
        return f"Could not take a screenshot: {e}"


def lock_screen() -> str:
    """Lock the Windows PC screen (needs user confirmation)."""
    if not IS_WINDOWS:
        return "(Demo) screen lock hoti."
    import ctypes
    ctypes.windll.user32.LockWorkStation()
    return "Screen lock kar di."


def system_status() -> str:
    """Get battery %, charging state, CPU and RAM usage of the PC."""
    parts = []
    b = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if b:
        parts.append(f"Battery {b.percent:.0f}% ({'charging' if b.power_plugged else 'not charging'})")
    parts.append(f"CPU {psutil.cpu_percent(interval=None):.0f}%")
    parts.append(f"RAM {psutil.virtual_memory().percent:.0f}% used")
    return ", ".join(parts)


SETTINGS_PAGES = {
    "wifi": "ms-settings:network-wifi", "wi-fi": "ms-settings:network-wifi", "internet": "ms-settings:network-status",
    "bluetooth": "ms-settings:bluetooth", "display": "ms-settings:display", "brightness": "ms-settings:display",
    "sound": "ms-settings:sound", "battery": "ms-settings:batterysaver", "power": "ms-settings:powersleep",
    "update": "ms-settings:windowsupdate", "apps": "ms-settings:appsfeatures", "storage": "ms-settings:storagesense",
    "notifications": "ms-settings:notifications", "night light": "ms-settings:nightlight", "airplane": "ms-settings:network-airplanemode",
    "hotspot": "ms-settings:network-mobilehotspot", "printer": "ms-settings:printers", "mouse": "ms-settings:mousetouchpad",
    "language": "ms-settings:regionlanguage", "date": "ms-settings:dateandtime", "focus": "ms-settings:quiethours",
}


def open_settings(page: str) -> str:
    """Open a Windows Settings page so the user can switch something on or off: wifi, bluetooth, display/brightness,
    sound, battery, power, update, apps, storage, notifications, night light, airplane, hotspot, printer, mouse,
    language, date, focus. (Switching Wi-Fi or Bluetooth itself needs admin rights, so open the page instead.)

    Args:
        page: Which settings page.
    """
    uri = SETTINGS_PAGES.get(str(page).lower().strip(), "")
    if not uri:
        return "I can open these settings pages: " + ", ".join(sorted(SETTINGS_PAGES))
    if not IS_WINDOWS:
        return f"(Demo) Settings > {page} would open on Windows."
    os.startfile(uri)
    return f"Opened {page} settings."


def set_brightness(level: int) -> str:
    """Set the laptop screen brightness, 0 to 100 (built-in screens; most external monitors do not support it).

    Args:
        level: Brightness percentage 0-100.
    """
    level = max(0, min(100, int(level)))
    if not IS_WINDOWS:
        return f"(Demo) Brightness {level}% hoti."
    cmd = f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1,{level})"
    try:  # level is an int from 0-100, so nothing from the user reaches the command as text
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Could not set the brightness: {type(e).__name__}"
    if r.returncode != 0:
        return "This screen does not allow brightness control from Windows. Use the monitor buttons, or open_settings('display')."
    return f"Brightness set to {level}%."


def power_timer(action: str, minutes: int = 0) -> str:
    """Shut down, restart or sleep the PC, now or after some minutes, or cancel a pending shutdown/restart
    (needs user confirmation). Unsaved work may be lost, so say that when asking.

    Args:
        action: 'shutdown', 'restart', 'sleep' or 'cancel'.
        minutes: Delay in minutes (0 = now). Ignored for 'sleep' and 'cancel'.
    """
    action = str(action).lower().strip()
    secs = max(0, min(int(minutes), 24 * 60)) * 60
    if action not in ("shutdown", "restart", "sleep", "cancel"):
        return "Use action 'shutdown', 'restart', 'sleep' or 'cancel'."
    if not IS_WINDOWS:
        return f"(Demo) {action} would run on Windows."
    if action == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "Putting the PC to sleep."
    args = {"shutdown": ["shutdown", "/s", "/t", str(secs)], "restart": ["shutdown", "/r", "/t", str(secs)],
            "cancel": ["shutdown", "/a"]}[action]
    r = subprocess.run(args, capture_output=True, timeout=15)
    if action == "cancel":
        return "Cancelled the pending shutdown/restart." if r.returncode == 0 else "There was no shutdown or restart pending."
    if r.returncode != 0:
        return f"Windows refused the {action} (code {r.returncode})."
    when = "now" if secs == 0 else f"in {secs // 60} minutes"
    return f"The PC will {action} {when}. Say 'shutdown cancel karo' to stop it."


# ---------------- Typing / automation ----------------

def type_text(text: str) -> str:
    """Type text into whatever window is active on the PC (needs user confirmation).

    Args:
        text: The text to type. Hindi/emoji supported via clipboard paste.
    """
    if len(text) > MAX_TYPE_CHARS:
        return f"That text is too long to type ({len(text)} characters, max {MAX_TYPE_CHARS})."
    try:
        import pyautogui
        import pyperclip
        time.sleep(1.5)  # time to focus the target window
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        return "Text typed."
    except (Exception, SystemExit) as e:
        return f"Could not type the text: {e}"


def press_keys(keys: str) -> str:
    """Press a keyboard shortcut on the PC, e.g. 'ctrl+s', 'alt+tab', 'win+d', 'enter' (needs user confirmation).

    Args:
        keys: Keys joined with '+', e.g. 'ctrl+shift+esc'.
    """
    combo = [k.strip().lower().replace("windows", "win") for k in keys.split("+")]
    if not combo or len(combo) > 4 or any(k not in ALLOWED_KEYS for k in combo):
        return "Those keys are not allowed."
    try:
        import pyautogui
        time.sleep(1)
        pyautogui.hotkey(*combo)
        return f"Pressed {keys}."
    except (Exception, SystemExit) as e:
        return f"Could not press the keys: {e}"


PC_TOOLS = [open_app, close_app, list_running_apps, search_files, recent_files, open_file, list_folder,
            set_volume, mute_volume, set_brightness, open_settings, take_screenshot, lock_screen, system_status,
            power_timer, type_text, press_keys]

# These change things the user may not expect, so the user is asked to confirm first.
NEEDS_CONFIRMATION = {"close_app", "lock_screen", "type_text", "press_keys", "power_timer"}

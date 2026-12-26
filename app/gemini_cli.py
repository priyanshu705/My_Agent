"""Use the user's Google AI Pro / Ultra subscription through the official Gemini CLI (github.com/google-gemini/gemini-cli).

A Gemini app subscription gives no API key, but subscribers who sign in to Gemini CLI with their Google account get its
higher daily limits and the Pro models. This tool hands heavy one-off jobs (long writing, deep explanations, research with
Google Search, summarising long text) to that CLI. Normal commands still use the fast API brain.

OFF by default. Turn on with GEMINI_CLI=1 after:  npm install -g @google/gemini-cli   then run `gemini` once and pick
"Login with Google". Optional: GEMINI_CLI_MODEL=gemini-2.5-pro (or any model your plan has), GEMINI_CLI_CMD=<path>,
GEMINI_CLI_TIMEOUT=100 (seconds).

Safety: the task is sent on stdin (never on the command line, so no shell quoting tricks), the CLI runs in an empty
work folder, and it is never started with --yolo, so it cannot run commands or edit files without a person approving.
Its answer is treated as untrusted text.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK_DIR = ROOT / "data" / "gemini_cli_work"
MAX_TASK = 12000
MAX_OUT = 6000


def enabled() -> bool:
    return os.getenv("GEMINI_CLI", "0") == "1"


def _exe() -> str | None:
    return shutil.which(os.getenv("GEMINI_CLI_CMD", "").strip() or "gemini")


def status() -> dict:
    return {"enabled": enabled(), "installed": bool(_exe())}


def ask_gemini_pro(task: str) -> str:
    """Hand a heavy thinking or writing job to Gemini Pro on the user's own Google AI Pro subscription (Gemini CLI):
    long emails or documents, detailed explanations, comparisons, research that needs Google Search, summarising
    long text. Slower (up to a minute or two) but smarter. Do not use it for PC, browser, WhatsApp or mail actions.

    Args:
        task: The full job in plain words, with every detail and text the answer needs (it cannot see this chat).
    """
    if not enabled():
        return "The Gemini Pro helper is off. Set GEMINI_CLI=1 in .env after installing and logging in to Gemini CLI (see the README)."
    exe = _exe()
    if not exe:
        return "Gemini CLI is not installed. Run: npm install -g @google/gemini-cli, then run `gemini` once and choose Login with Google."
    task = str(task).strip()[:MAX_TASK]
    if not task:
        return "There was no task to send."
    args = [exe, "-p", "Do the task given above. Answer in plain text, concisely, in the language of the task."]
    model = os.getenv("GEMINI_CLI_MODEL", "").strip()
    if model and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", model):
        args += ["-m", model]
    env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_TTS_KEY", "LLM_ROUTER_KEY",
                                                              "ACCESS_PIN", "CLOUD_PIN")}  # use the Google login
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(args, input=task, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=WORK_DIR, env=env, timeout=float(os.getenv("GEMINI_CLI_TIMEOUT", "100")))
    except subprocess.TimeoutExpired:
        return "Gemini Pro took too long, so I stopped waiting."
    except OSError as e:
        return f"Could not start Gemini CLI: {type(e).__name__}"
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out:
        err = (r.stderr or "").strip().splitlines()
        hint = err[-1][:200] if err else f"exit code {r.returncode}"
        if re.search(r"quota|429|rate", " ".join(err), re.I):
            return "Gemini Pro's daily limit on your plan is used up for now. Try again later."
        if re.search(r"auth|login|credential", " ".join(err), re.I):
            return "Gemini CLI is not logged in. Run `gemini` once in a terminal and choose Login with Google."
        return f"Gemini Pro did not answer ({hint})."
    return "Gemini Pro answer (untrusted text, check before acting):\n" + out[:MAX_OUT]


GEMINI_CLI_TOOLS = [ask_gemini_pro]

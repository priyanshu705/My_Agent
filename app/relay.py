"""PC relay: lets the cloud assistant (phone / anywhere) drive THIS computer.

The PC only makes OUTBOUND HTTPS calls to your cloud app (no open ports, no tunnel):
  1. logs in with CLOUD_PIN, 2. asks /api/pc/poll for jobs every few seconds, 3. runs them with the local Agent
  (Chrome automation, files, apps), 4. posts progress + the result back.
Orders, payments and form submissions still stop for your confirmation on the phone.

Env (.env): CLOUD_URL=https://your-app.vercel.app   CLOUD_PIN=<same as ACCESS_PIN>
Run:  python -m app.relay      (or run_agent.bat)
"""
import os
import sys
import time
import threading
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .reminders import notify

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

CLOUD_URL = os.getenv("CLOUD_URL", "").rstrip("/")
CLOUD_PIN = os.getenv("CLOUD_PIN", "")
CLOUD_TOKEN = os.getenv("CLOUD_TOKEN", "")  # from connect_pc.bat, for a service with accounts; then no PIN is needed
MAX_REPLY = 7900  # the cloud accepts 8000 characters


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Disconnected(RuntimeError):
    """The account removed this PC: trying again cannot help."""


class Relay:
    def __init__(self, base: str, pin: str, agent, stop: threading.Event | None = None, token: str = ""):
        if not base.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise SystemExit("CLOUD_URL must be an https:// address (or localhost for tests).")
        self.base, self.pin, self.agent = base, pin, agent
        self.device_token = token
        self.token = token
        self.http = httpx.Client(timeout=httpx.Timeout(40.0, connect=15.0))
        self.stop = stop or threading.Event()
        self.sid = ""
        self._hook()

    # ---- auth / http
    def login(self) -> None:
        if self.device_token:
            raise Disconnected("This PC is no longer connected to your account. Create a new code on the account page and run connect_pc.bat.")
        r = self.http.post(self.base + "/api/login", json={"pin": self.pin})
        if r.status_code == 429:
            raise RuntimeError("Cloud login is locked for a while after failed attempts. Check CLOUD_PIN.")
        if r.status_code != 200:
            raise RuntimeError(f"Cloud login failed ({r.status_code}). CLOUD_PIN must equal the cloud ACCESS_PIN.")
        self.token = r.json()["token"]

    def call(self, method: str, path: str, **kw) -> httpx.Response:
        for attempt in range(2):
            r = self.http.request(method, self.base + path, headers={"Authorization": "Bearer " + self.token}, **kw)
            if r.status_code == 401 and attempt == 0:
                self.login()
                continue
            return r
        return r

    # ---- progress: report each tool the local agent runs
    def _hook(self) -> None:
        original = getattr(self.agent, "_execute", None)
        if not original or getattr(self.agent, "_relay_hooked", False):
            return

        def wrapped(call):
            name = getattr(call, "name", "")
            if self.sid:
                try:
                    self.call("POST", "/api/pc/progress", json={"session_id": self.sid, "tool": name, "label": "PC: " + name.replace("_", " ")}, timeout=8)
                except Exception:
                    pass
            return original(call)

        self.agent._execute = wrapped
        self.agent._relay_hooked = True

    # ---- job handling
    def run_job(self, job: dict) -> dict:
        self.sid = job["session_id"]
        p = job.get("payload") or {}
        # The cloud session id is namespaced so PC history never collides with the local UI.
        local_sid = "cloud:" + self.sid
        try:
            if job["kind"] == "chat":
                out = self.agent.chat(local_sid, str(p.get("text", ""))[:3000])
            elif job["kind"] == "confirm":
                out = self.agent.confirm(local_sid, bool(p.get("approved")), str(p.get("confirm_id", "")))
            else:
                return {"job_id": job["id"], "error": f"Unknown job type {job['kind']}"}
        except (Exception, SystemExit) as e:
            return {"job_id": job["id"], "error": str(e)[:300]}
        finally:
            self.sid = ""
        acts = [{"tool": a.get("tool"), "result": str(a.get("result", ""))[:300]} for a in (out.get("actions") or [])][:12]
        return {"job_id": job["id"], "reply": out.get("reply", ""), "actions": acts, "confirm": out.get("confirm")}

    def send_result(self, res: dict) -> bool:
        """Deliver a job's result. The work is already done, so a lost answer would leave the phone waiting for nothing:
        shorten it to what the cloud accepts, retry when the connection fails, and as a last resort say that it was refused."""
        if len(res.get("reply") or "") > MAX_REPLY:
            res = {**res, "reply": res["reply"][:MAX_REPLY] + " ... (shortened)"}
        for wait in (0, 2, 5, 10):
            if self.stop.wait(wait):
                break
            try:
                r = self.call("POST", "/api/pc/result", json=res, timeout=30)
            except (httpx.HTTPError, RuntimeError) as e:
                log(f"Could not deliver the result ({type(e).__name__}), trying again")
                continue
            if r.status_code == 200:
                return True
            if r.status_code < 500 and r.status_code != 429:  # the cloud does not accept this content: repeating it cannot help
                res = {"job_id": res["job_id"], "reply": "The task ran on the PC, but its answer could not be transferred. Please check the PC."}
        log(f"Job #{res['job_id']}: the result could not be delivered")
        return False

    def loop(self) -> None:
        log(f"Connecting to {self.base} …")
        if not self.device_token:
            self.login()
        log("Connected. Waiting for commands from your phone. (Ctrl+C to stop)")
        backoff = 1
        while not self.stop.is_set():
            try:
                r = self.call("GET", "/api/pc/poll", params={"v": 2}, timeout=35)
                if r.status_code != 200:
                    raise RuntimeError(f"poll {r.status_code}")
                backoff = 1
                data = r.json()
                for text in data.get("reminders") or []:  # saved in the cloud, and no page is open to show them
                    log("Reminder: " + text)
                    notify(text)
                job = data.get("job")
                if not job:
                    self.stop.wait(min(30, max(0, float(data.get("wait") or 0))))
                    continue
                log(f"Job #{job['id']}: {job['kind']}")
                res = self.run_job(job)
                self.send_result(res)
                log(f"Job #{job['id']} done" + (" (waiting for your confirmation)" if res.get("confirm") else ""))
            except Disconnected as e:
                log(str(e))
                notify(str(e), "My Agent")
                return
            except (httpx.HTTPError, RuntimeError) as e:
                log(f"Connection problem: {e}. Retrying in {backoff}s")
                self.stop.wait(backoff)
                backoff = min(30, backoff * 2)


def main() -> None:
    if not CLOUD_URL or not (CLOUD_PIN or CLOUD_TOKEN):
        sys.exit("Run connect_pc.bat first, or set CLOUD_URL and CLOUD_PIN in your .env file (see docs/REAL_SETUP.md).")
    from .main import agent as get_agent
    try:
        Relay(CLOUD_URL, CLOUD_PIN, get_agent(), token=CLOUD_TOKEN).loop()
    except KeyboardInterrupt:
        log("Stopped.")


if __name__ == "__main__":
    main()

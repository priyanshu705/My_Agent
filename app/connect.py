"""Connect this PC to an account of the hosted service: python -m app.connect https://service.example ABCD-2345

The code comes from the account page, works once and for ten minutes. The PC gets a token of its own, which is saved in .env
and can be withdrawn on the account page at any time. If there is no AI key on this PC, the service's AI is used.
"""

import os
import platform
import sys
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

from .setup_api import ENV_FILE, write_env


def connect(address: str, code: str, path=None) -> str:
    address = address.strip().rstrip("/")
    if "://" not in address:
        address = "https://" + address
    u = urlsplit(address)
    if not u.hostname or u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("The address must start with https://")
    try:
        r = httpx.post(address + "/api/devices/pair", json={"code": code, "name": platform.node()[:60] or "PC"}, timeout=30)
    except httpx.HTTPError as e:
        raise SystemExit(f"The service cannot be reached ({type(e).__name__}). Check the address and your internet connection.")
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code != 200 or not str(d.get("token", "")).startswith("dev_"):
        raise SystemExit(d["detail"] if isinstance(d.get("detail"), str) else f"The service refused this ({r.status_code}). Check the address and the code.")
    values = {"CLOUD_URL": address, "CLOUD_TOKEN": d["token"]}
    load_dotenv(path or ENV_FILE)
    key = os.getenv("GEMINI_API_KEY", "").strip()
    old_router = os.getenv("LLM_ROUTER_URL", "").strip()
    if (not key or key == "paste_your_key_here") and (not old_router or old_router.endswith("/api/llm/v1")):
        values.update(LLM_ROUTER_URL=address + "/api/llm/v1", LLM_ROUTER_KEY=d["token"])
    write_env(values, path)
    return d.get("email", "")


def main() -> None:
    args = sys.argv[1:]
    address = args[0] if args else input("Address of the service (https://...): ")
    code = args[1] if len(args) > 1 else input("Code from your account page: ")
    print(f"This PC is connected to {connect(address, code)}. Start it with run_agent.bat.")


if __name__ == "__main__":
    main()

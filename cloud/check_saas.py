"""Before opening the service with accounts to others: python cloud/check_saas.py settings.env

Reads the same variables as the Vercel project (NAME=value lines) and checks them against the real services. Changes nothing, spends
nothing except one tiny AI request, and never prints a key."""

import os
import sys
from pathlib import Path

import httpx

bad = 0


def say(ok: bool, what: str, help_: str = "") -> None:
    global bad
    bad += not ok
    print(("PASS  " if ok else "FAIL  ") + what + ("" if ok or not help_ else "\n      " + help_))


def attempt(what: str, help_: str, test) -> None:
    try:
        say(bool(test()), what, help_)
    except Exception as e:
        say(False, what, f"{help_} ({type(e).__name__})")


def main() -> int:
    if len(sys.argv) > 1:
        for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
            name, eq, value = line.partition("=")
            if eq and not name.strip().startswith("#"):
                os.environ[name.strip()] = value.strip().strip('"')
    e = lambda n: os.getenv(n, "").strip()  # noqa: E731
    url, service, anon = e("SUPABASE_URL").rstrip("/"), e("SUPABASE_SERVICE_KEY"), e("SUPABASE_ANON_KEY")
    http = httpx.Client(timeout=30)

    def db(path, key, **k):
        return http.request(k.pop("method", "GET"), f"{url}/rest/v1/{path}", headers={"apikey": key, "Authorization": "Bearer " + key}, **k)

    say(e("ACCOUNTS") == "1", "ACCOUNTS=1")
    for n, least in (("SESSION_SECRET", 32), ("DATA_KEY", 32), ("PROXY_SECRET", 24), ("CRON_SECRET", 16)):
        say(len(e(n)) >= least, f"{n} is long enough", 'Use a new random value: python -c "import secrets; print(secrets.token_urlsafe(48))"')
    say(len({e(n) for n in ("SESSION_SECRET", "DATA_KEY", "PROXY_SECRET", "CRON_SECRET")}) == 4, "the four secrets are different")
    site = e("SITE_URL").rstrip("/")
    say(site.startswith("https://"), "SITE_URL starts with https://")
    say("@" in e("ADMIN_EMAILS"), "ADMIN_EMAILS names an administrator")
    say(bool(anon and service and anon != service), "Supabase: two different keys")

    attempt("Supabase: the tables of cloud/migrations exist", "Run all files of cloud/migrations in name order.",
            lambda: all(db(f"{t}?select={col}&limit=1", service).status_code == 200 for t, col in (("agent_sessions", "user_id"), ("agent_accounts", "plan"), ("agent_usage", "n"), ("agent_devices", "token_hash"))))
    attempt("Supabase: visitors cannot read the tables", "Row level security is off. Run cloud/migrations again.",
            lambda: all((r := db(f"{t}?limit=1", anon)).status_code in (401, 403) or r.json() == [] for t in ("agent_accounts", "agent_messages", "agent_kv", "agent_notes", "agent_devices")))
    attempt("Supabase: visitors cannot run the functions", "Run 20270101_accounts.sql again.",
            lambda: db("rpc/agent_hit_rate", anon, method="POST", json={"p_key": "check", "p_limit": 1, "p_seconds": 1}).status_code in (401, 403, 404))
    settings = {}
    attempt("Supabase Auth answers", "Check SUPABASE_URL and SUPABASE_ANON_KEY.",
            lambda: settings.update(http.get(url + "/auth/v1/settings", headers={"apikey": anon}).raise_for_status().json()) or True)
    if settings:
        say(settings.get("external", {}).get("email") is True and not settings.get("disable_signup"), "Supabase Auth: sign-up by email is on")
        say(settings.get("mailer_autoconfirm") is False, "Supabase Auth: addresses must be confirmed", 'Authentication, Sign In / Providers, Email: switch "Confirm email" on.')
    if e("LLM_ROUTER_KEY"):
        attempt("AI router answers", "Check LLM_ROUTER_URL and LLM_ROUTER_KEY.", lambda: http.get(e("LLM_ROUTER_URL").rstrip("/") + "/models", headers={"Authorization": "Bearer " + e("LLM_ROUTER_KEY")}).status_code == 200)
    if e("GEMINI_API_KEY"):
        attempt("Gemini answers", "Check GEMINI_API_KEY and its billing account.", lambda: http.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 1}, headers={"x-goog-api-key": e("GEMINI_API_KEY")}).status_code == 200)
    say(bool(e("LLM_ROUTER_KEY") or e("GEMINI_API_KEY")), "an AI key is set")
    pay = [n for n in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET", "RAZORPAY_PLAN_PRO") if e(n)]
    if pay:
        say(len(pay) == 4, "Razorpay: all four settings are there")
        attempt("Razorpay: the plan exists", "Check the keys and RAZORPAY_PLAN_PRO.", lambda: http.get("https://api.razorpay.com/v1/plans/" + e("RAZORPAY_PLAN_PRO"), auth=(e("RAZORPAY_KEY_ID"), e("RAZORPAY_KEY_SECRET"))).status_code == 200)
        say(e("RAZORPAY_KEY_ID").startswith("rzp_live_"), "Razorpay: live keys, not test keys")
    else:
        print("NOTE  Paid plans are off (no Razorpay settings).")
    if site.startswith("https://"):
        attempt("the website answers and is ready", "Deploy both projects and set the variables in Vercel.", lambda: http.get(site + "/api/ping").json().get("ready") is True)
        attempt("the website sends the visitor's address with the right PROXY_SECRET", "Set the same PROXY_SECRET in both Vercel projects.",
                lambda: http.get(site + "/api/ping").headers.get("x-proxy") == "ok")
        attempt("terms and privacy policy are complete", "Set NEXT_PUBLIC_COMPANY, NEXT_PUBLIC_SUPPORT_EMAIL and NEXT_PUBLIC_ADDRESS in the website's project, then deploy again.",
                lambda: all("Draft." not in http.get(f"{site}/{p}").text for p in ("terms", "privacy")))
    print(f"\n{bad} problem(s)." if bad else "\nEverything that can be checked from here is fine.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

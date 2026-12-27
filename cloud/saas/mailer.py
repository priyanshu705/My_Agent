"""Reminders by email, for people who had neither the app open nor their PC on when a reminder was due.

Something has to call /api/cron/reminders every minute (Supabase pg_cron or any cron service, see docs/SAAS_SETUP.md).
Off until SMTP_HOST and MAIL_FROM are set."""

import logging
import smtplib
import ssl
import sys
from email.message import EmailMessage

c = sys.modules["cloud_index"]
log = logging.getLogger("agent")


def enabled() -> bool:
    return bool(c.env("SMTP_HOST") and c.env("MAIL_FROM"))


def connect() -> smtplib.SMTP:
    host, port, user = c.env("SMTP_HOST"), int(c.env("SMTP_PORT", "587")), c.env("SMTP_USER")
    context = ssl.create_default_context()
    s = smtplib.SMTP_SSL(host, port, timeout=15, context=context) if port == 465 else smtplib.SMTP(host, port, timeout=15)
    if port != 465 and host not in ("127.0.0.1", "localhost"):
        s.starttls(context=context)  # the password is never sent unencrypted
    if user:
        s.login(user, c.env("SMTP_PASSWORD"))
    return s


def send_due_reminders() -> dict:
    if not enabled():
        return {"ok": True, "sent": 0}
    from saas import accounts
    rows = accounts.rpc("agent_claim_reminders", {"p_limit": 50})  # each one is given out once, also to two calls at the same time
    sent, failed = 0, []
    smtp = None
    for r in rows:
        try:
            smtp = smtp or connect()
            m = EmailMessage()
            text = " ".join(r["text"].split())
            m["From"], m["To"], m["Subject"] = c.env("MAIL_FROM"), r["email"], "Reminder: " + text[:80]
            m.set_content(f"{text}\n\nYou set this reminder in My Agent: {c.env('SITE_URL')}\n"
                          "You get this email because the app was not open. Switch it off under Account.\n")
            smtp.send_message(m)
            sent += 1
        except (OSError, smtplib.SMTPException) as e:
            log.error("a reminder email failed: %s", type(e).__name__)
            failed.append(r["id"])
            smtp = None  # start a new connection for the next one
    if smtp:
        try:
            smtp.quit()
        except (OSError, smtplib.SMTPException):
            pass
    if failed:  # try again with the next call
        c.sb_any("PATCH", "agent_reminders", {"id": "in.(" + ",".join(str(int(i)) for i in failed) + ")"}, {"emailed_at": None}, prefer="return=minimal")
    return {"ok": not failed, "sent": sent}

"""Paid plans with Razorpay subscriptions. Off until RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET and
RAZORPAY_PLAN_PRO are set. Card data never touches this server: the customer pays on Razorpay's own page.

A message from Razorpay is only a hint that something changed. What counts is asked from Razorpay's API each time, so
messages that are repeated, late, out of order or replayed cannot give or take a plan.
"""

import hashlib
import hmac
import json
import logging
import re
import sys
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request

c = sys.modules["cloud_index"]
log = logging.getLogger("agent")
router = APIRouter()
PAID = {"active", "authenticated", "pending"}  # pending: a payment failed and Razorpay is trying again


def enabled() -> bool:
    return all(c.env(n) for n in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET", "RAZORPAY_PLAN_PRO"))


def call(method: str, path: str, body: dict | None = None) -> dict:
    try:
        r = c._http.request(method, c.env("RAZORPAY_URL", "https://api.razorpay.com").rstrip("/") + "/v1" + path, json=body,
                            auth=(c.env("RAZORPAY_KEY_ID"), c.env("RAZORPAY_KEY_SECRET")), timeout=15)
    except httpx.HTTPError as e:
        log.error("payment service not reachable: %s", type(e).__name__)
        raise HTTPException(503, "The payment service is not answering. Please try again in a moment.")
    if r.status_code >= 400:
        log.error("payment service answered %s: %s", r.status_code, r.text[:200])
        raise HTTPException(502, "The payment service refused this. Please try again later.")
    return r.json()


def cancel(subscription_id: str, now: bool = False) -> None:
    if not enabled():
        return
    state = call("GET", f"/subscriptions/{subscription_id}")["status"]
    if state not in ("cancelled", "completed", "expired"):
        call("POST", f"/subscriptions/{subscription_id}/cancel", {"cancel_at_cycle_end": 0 if now else 1})


def refresh(subscription_id: str) -> None:
    """Bring one account in line with what Razorpay says about its subscription."""
    from saas import accounts
    fields = "user_id,plan,subscription_id,subscription_status,paid_until"
    rows = c.sb_any("GET", "agent_accounts", {"subscription_id": f"eq.{subscription_id}", "select": fields})
    s = call("GET", f"/subscriptions/{subscription_id}")
    if not rows:
        rows = adopt(s, fields)
    if not rows:
        return
    uid = rows[0]["user_id"]
    if s.get("plan_id") != c.env("RAZORPAY_PLAN_PRO"):
        log.error("a subscription has an unknown plan")
        return
    paid_until = datetime.fromtimestamp(s["current_end"], timezone.utc) if s.get("current_end") else None
    values = {"subscription_status": s["status"]}
    if s.get("paid_count", 0) > 0 and paid_until:  # a paid time stays paid, also after a cancellation; it then runs out by itself
        old = rows[0]["paid_until"]
        if s["status"] not in ("active", "completed") and old and accounts.when(old) < paid_until.timestamp():
            values.update(plan="pro")  # the next payment failed: Razorpay already shows the new period, but nobody has paid for it
        else:
            values.update(plan="pro", paid_until=paid_until.isoformat())
    accounts.change_account(uid, values)
    if values.get("plan", rows[0]["plan"]) != rows[0]["plan"] or s["status"] != rows[0]["subscription_status"]:
        accounts.audit(uid, "subscription " + s["status"], None, values.get("plan", ""))


def adopt(s: dict, fields: str) -> list:
    """Paid, but not the subscription we have on file: the customer opened two payment pages and used the other one."""
    from saas import accounts
    uid = (s.get("notes") or {}).get("user_id", "") if isinstance(s.get("notes"), dict) else ""
    if s.get("status") != "active" or not re.fullmatch(r"[0-9a-f-]{36}", uid):
        return []
    acc = accounts.account(uid, fresh=True)
    if not acc or acc["subscription_status"] == "active":
        log.critical("subscription %s is being paid but belongs to no account, or to one that already pays: cancel and refund it", s["id"])
        return []
    accounts.change_account(uid, {"subscription_id": s["id"]})
    return c.sb_any("GET", "agent_accounts", {"user_id": f"eq.{uid}", "select": fields})


@router.post("/api/billing/checkout")
def checkout(request: Request):
    from saas import accounts
    if not enabled():
        raise HTTPException(400, "Paid plans are not available yet.")
    p = c.person()
    accounts.need_rate("checkout:" + p.uid, 10, 3600)
    acc = accounts.account(p.uid, fresh=True)
    if acc["subscription_id"]:
        s = call("GET", f"/subscriptions/{acc['subscription_id']}")
        if s["status"] == "created" and s.get("short_url"):  # started earlier and not paid yet: go on with that one
            return {"url": s["short_url"]}
        if s["status"] in PAID and not s.get("cancel_at_cycle_end") and not s.get("has_scheduled_changes"):
            raise HTTPException(400, "You already have a subscription.")
        if s["status"] == "halted":  # given up after failed payments; it must not start again next to the new one
            cancel(s["id"], now=True)
    s = call("POST", "/subscriptions", {"plan_id": c.env("RAZORPAY_PLAN_PRO"), "total_count": 120, "customer_notify": 1, "notes": {"user_id": p.uid}})
    if not re.fullmatch(r"sub_[A-Za-z0-9]{4,40}", s.get("id", "")) or not str(s.get("short_url", "")).startswith("https://"):
        raise HTTPException(502, "The payment service gave an unexpected answer.")
    accounts.change_account(p.uid, {"subscription_id": s["id"], "subscription_status": s["status"]})
    accounts.audit(p.uid, "started a subscription", request)
    return {"url": s["short_url"]}


@router.post("/api/billing/cancel")
def stop(request: Request):
    from saas import accounts
    p = c.person()
    acc = accounts.account(p.uid, fresh=True)
    if not acc["subscription_id"] or not enabled():
        raise HTTPException(400, "There is no subscription.")
    cancel(acc["subscription_id"])
    refresh(acc["subscription_id"])
    accounts.audit(p.uid, "cancelled the subscription", request)
    return {"ok": True, "message": "Your subscription ends with the time you have already paid for."}


@router.post("/api/billing/refresh")
def check_payment():
    """The customer is back from the payment page: do not wait for Razorpay's message."""
    from saas import accounts
    p = c.person()
    accounts.need_rate("billing:" + p.uid, 30, 3600)
    acc = accounts.account(p.uid, fresh=True)
    if acc["subscription_id"] and enabled():
        refresh(acc["subscription_id"])
    return {"ok": True, "plan": accounts.current_plan(accounts.account(p.uid, fresh=True))}


@router.post("/api/billing/webhook")
async def webhook(request: Request):
    from starlette.concurrency import run_in_threadpool
    raw = await request.body()
    good = hmac.new(c.env("RAZORPAY_WEBHOOK_SECRET").encode(), raw, hashlib.sha256).hexdigest()
    if not enabled() or not hmac.compare_digest(good.encode(), request.headers.get("x-razorpay-signature", "").encode()):
        raise HTTPException(400, "Wrong signature.")
    try:
        sid = json.loads(raw)["payload"]["subscription"]["entity"]["id"]
    except (ValueError, KeyError, TypeError):
        return {"ok": True}  # about something else
    if re.fullmatch(r"sub_[A-Za-z0-9]{4,40}", str(sid)):
        await run_in_threadpool(refresh, sid)  # an error here answers 5xx, and Razorpay sends the message again
    return {"ok": True}

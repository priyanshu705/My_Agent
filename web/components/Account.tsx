"use client";
import { useCallback, useEffect, useState } from "react";
import { Copy, CreditCard, KeyRound, LogOut, MonitorSmartphone, RefreshCw, Trash2 } from "lucide-react";
import { api, setToken } from "@/lib/api";
import { useStore } from "@/lib/store";
import { fmtDate } from "@/lib/activity";
import { Badge, Button, Card, Dialog, Field, Input, PageHeader } from "./ui";

type Plan = { label: string; messages: number; steps: number; voice: number; pcs: number; price: string };
type Info = {
  email: string; name: string; timezone: string; email_reminders: boolean | null; created_at: string; admin: boolean; plan: string; plans: Record<string, Plan>;
  usage: Record<"messages" | "steps" | "voice", { used: number; limit: number }>;
  billing: { enabled: boolean; status: string; paid_until: string | null };
  devices: { id: string; name: string; created_at: string; last_seen: string | null }[]; activity: { at: string; event: string; ip: string }[];
};
const USAGE = { messages: "Messages", steps: "AI steps", voice: "Spoken characters" } as const;
const post = <T = { message?: string; token?: string }>(path: string, json: unknown = {}) => api<T>(path, { method: "POST", json, timeout: 40000 });

function Meter({ label, used, limit }: { label: string; used: number; limit: number }) {
  const part = Math.min(100, limit ? (used / limit) * 100 : 100);
  return (
    <div><div className="flex justify-between text-sm"><span>{label}</span><span className="text-muted">{used.toLocaleString()} of {limit.toLocaleString()}</span></div>
      <div role="progressbar" aria-label={label} aria-valuenow={used} aria-valuemin={0} aria-valuemax={limit} className="mt-1 h-2 overflow-hidden rounded-full bg-line"><div className={part >= 90 ? "h-full bg-danger-solid" : "h-full bg-primary"} style={{ width: `${part}%` }} /></div></div>
  );
}

export default function Account() {
  const { toast, set, logout, useToken } = useStore();
  const [info, setInfo] = useState<Info | null>(null); const [failed, setFailed] = useState(""); const [busy, setBusy] = useState("");
  const [code, setCode] = useState<{ code: string; minutes: number } | null>(null);
  const [name, setName] = useState(""); const [zone, setZone] = useState("");
  const [dialog, setDialog] = useState<"" | "password" | "delete">(""); const [current, setCurrent] = useState(""); const [next, setNext] = useState(""); const [problem, setProblem] = useState("");

  const load = useCallback(async () => {
    try { const i = await api<Info>("/api/account", { timeout: 20000 }); setInfo(i); setName(i.name); setZone(i.timezone); setFailed(""); }
    catch (e: any) { setFailed(e?.message || "Your account could not be loaded."); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const run = async (what: string, job: () => Promise<string | void>) => {
    if (busy) return; setBusy(what);
    try { const m = await job(); if (m) toast(m); } catch (e: any) { toast(e?.message || "That did not work.", true); } finally { setBusy(""); }
  };
  if (!info) return failed ? <div className="space-y-3 py-8 text-center"><p role="alert" className="text-sm text-danger-text">{failed}</p><Button icon={RefreshCw} onClick={() => void load()}>Try again</Button></div> : <p role="status" className="py-8 text-center text-sm text-muted">Loading…</p>;

  const plan = info.plans[info.plan]; const pro = info.plans.pro; const paying = ["active", "authenticated", "pending"].includes(info.billing.status);
  const zones: string[] = (Intl as any).supportedValuesOf?.("timeZone") ?? [info.timezone];
  const close = () => { setDialog(""); setCurrent(""); setNext(""); setProblem(""); };
  const confirmDialog = async () => {
    setBusy("dialog"); setProblem("");
    try {
      if (dialog === "password") { const r = await post("/api/account/password", { current, password: next }); setToken(r.token!); close(); toast("Your password is changed. Other devices have to sign in again."); void load(); }
      else { const r = await post("/api/account/delete", { password: current }); close(); await logout(); set({ loginError: r.message || "Your account is deleted." }); }
    } catch (e: any) { setProblem(e?.message || "That did not work."); } finally { setBusy(""); }
  };

  return (
    <div className="space-y-5">
      <PageHeader title="Account" subtitle={info.email} />

      <Card className="p-5" aria-labelledby="acc-plan">
        <div className="flex flex-wrap items-center justify-between gap-2"><h2 id="acc-plan" className="text-base font-semibold">Your plan: {plan.label}</h2>
          {info.billing.status && <Badge tone={paying ? "success" : "neutral"}>{info.billing.status}</Badge>}</div>
        <p className="mt-1 text-sm text-muted">Used today. The limits start again at midnight UTC.{info.plan !== "free" && info.billing.paid_until ? ` Paid until ${fmtDate(info.billing.paid_until)}.` : ""}</p>
        <div className="mt-4 space-y-3">{(Object.keys(USAGE) as (keyof typeof USAGE)[]).map((k) => <Meter key={k} label={USAGE[k]} {...info.usage[k]} />)}</div>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {info.billing.enabled && info.plan === "free" && <>
            <Button variant="primary" icon={CreditCard} loading={busy === "pay"} disabled={!!busy} onClick={() => void run("pay", async () => { const r = await post<{ url: string }>("/api/billing/checkout"); if (!/^https:\/\//.test(r.url)) throw new Error("The payment page could not be opened."); location.href = r.url; })}>Get {pro.label}{pro.price ? ` (${pro.price})` : ""}</Button>
            <p className="text-sm text-muted">{pro.messages.toLocaleString()} messages a day, {pro.pcs} PCs</p></>}
          {info.billing.enabled && info.billing.status && <Button size="sm" icon={RefreshCw} loading={busy === "check"} disabled={!!busy} onClick={() => void run("check", async () => { await post("/api/billing/refresh"); await load(); return "Payment status updated."; })}>Check payment</Button>}
          {paying && <Button size="sm" loading={busy === "stop"} disabled={!!busy} onClick={() => { if (window.confirm("Stop the subscription? Your plan stays until the end of the time you have paid for.")) void run("stop", async () => { const r = await post("/api/billing/cancel"); await load(); return r.message; }); }}>Stop subscription</Button>}
          {!info.billing.enabled && <p className="text-sm text-muted">Paid plans are not available yet.</p>}
        </div>
      </Card>

      <Card className="p-5" aria-labelledby="acc-pcs">
        <h2 id="acc-pcs" className="text-base font-semibold">Your PCs <span className="font-normal text-muted">({info.devices.length} of {plan.pcs})</span></h2>
        <p className="mt-1 text-sm text-muted">A connected PC can open apps, find files, use WhatsApp and work in Chrome for you. It works only while the agent runs on it.</p>
        {info.devices.length > 0 && <ul className="mt-3 divide-y divide-line">{info.devices.map((d) => (
          <li key={d.id} className="flex flex-wrap items-center gap-3 py-2.5"><MonitorSmartphone size={18} className="text-primary-text" aria-hidden />
            <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{d.name}</p><p className="text-xs text-muted">Connected {fmtDate(d.created_at)}{d.last_seen ? ` · last seen ${fmtDate(d.last_seen)}` : " · not seen yet"}</p></div>
            <Button size="sm" variant="ghost" icon={Trash2} disabled={!!busy} aria-label={`Remove ${d.name}`} onClick={() => { if (window.confirm(`Remove ${d.name}? It can no longer work for your account.`)) void run("dev", async () => { await api("/api/devices/" + d.id, { method: "DELETE" }); await load(); return "The PC is removed."; }); }}>Remove</Button></li>))}</ul>}
        {code ? (
          <div className="mt-4 rounded-xl bg-primary-soft p-4" role="status">
            <p className="text-sm">On the PC open the My Agent folder, double-click <strong>connect_pc.bat</strong>, and enter:</p>
            <dl className="mt-2 grid grid-cols-[auto,1fr] items-center gap-x-4 gap-y-1 text-sm"><dt className="text-muted">Address</dt><dd className="break-all font-medium">{typeof location === "undefined" ? "" : location.origin}</dd>
              <dt className="text-muted">Code</dt><dd className="flex items-center gap-2 font-mono text-xl font-semibold tracking-widest" data-testid="pair-code">{code.code}<Button size="sm" icon={Copy} aria-label="Copy the code" onClick={() => void navigator.clipboard?.writeText(code.code).then(() => toast("Copied."))}>Copy</Button></dd></dl>
            <p className="mt-2 text-xs text-muted">Works once, for {code.minutes} minutes. Do not share it: whoever enters it controls that place in your account.</p>
            <Button size="sm" className="mt-3" onClick={() => { setCode(null); void load(); }}>Done</Button>
          </div>
        ) : <Button className="mt-4" variant="primary" icon={MonitorSmartphone} loading={busy === "code"} disabled={!!busy || info.devices.length >= plan.pcs} onClick={() => void run("code", async () => { setCode(await post("/api/devices/code")); })}>Connect a PC</Button>}
      </Card>

      <Card className="p-5" aria-labelledby="acc-me"><h2 id="acc-me" className="text-base font-semibold">About you</h2>
        <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); void run("me", async () => { await post("/api/account", { name, timezone: zone }); await load(); await useStore.getState().refreshStatus(); return "Saved."; }); }}>
          <label className="text-sm font-medium">Name<Input className="mt-1" value={name} maxLength={60} autoComplete="name" onChange={(e) => setName(e.target.value)} /></label>
          <label className="text-sm font-medium">Time zone<select value={zone} onChange={(e) => setZone(e.target.value)} className="mt-1 min-h-[44px] w-full rounded-lg border border-control bg-card px-3 text-sm">{(zones.includes(zone) ? zones : [zone, ...zones]).map((z) => <option key={z}>{z}</option>)}</select></label>
          <div><Button type="submit" loading={busy === "me"} disabled={!!busy || (name === info.name && zone === info.timezone)}>Save</Button></div>
        </form>
        {info.email_reminders !== null && <label className="mt-3 flex min-h-[44px] items-center gap-3 text-sm"><input type="checkbox" className="h-6 w-6 shrink-0 accent-primary" checked={info.email_reminders} disabled={!!busy}
          onChange={(e) => { const on = e.target.checked; void run("mail", async () => { await post("/api/account", { email_reminders: on }); await load(); return "Saved."; }); }} />Email me a reminder when neither the app nor my PC could show it</label>}
      </Card>

      <Card className="p-5" aria-labelledby="acc-safe"><h2 id="acc-safe" className="text-base font-semibold">Security</h2>
        <div className="mt-1 divide-y divide-line">
          <Field label="Password"><Button size="sm" icon={KeyRound} onClick={() => setDialog("password")}>Change password</Button></Field>
          <Field label="Other devices" hint="Ends every other sign-in, for example on a lost phone. Your PCs stay connected."><Button size="sm" icon={LogOut} loading={busy === "all"} disabled={!!busy} onClick={() => void run("all", async () => { const r = await post("/api/account/signout-all"); await useToken(r.token!); await load(); return "All other devices are signed out."; })}>Sign out everywhere else</Button></Field>
          <Field label="Delete account" hint="Deletes your chats, notes and all other data, and stops the subscription. This cannot be undone. Download a copy first under Settings."><Button size="sm" variant="danger" icon={Trash2} onClick={() => setDialog("delete")}>Delete account</Button></Field>
        </div>
        <details className="mt-3"><summary className="flex min-h-[44px] cursor-pointer items-center text-sm font-medium text-primary-text">Recent activity</summary>
          <ul className="divide-y divide-line text-sm">{info.activity.map((a, i) => <li key={i} className="flex flex-wrap justify-between gap-x-4 py-2"><span className="first-letter:uppercase">{a.event}</span><span className="text-xs text-muted">{fmtDate(a.at)}{a.ip ? ` · ${a.ip}` : ""}</span></li>)}</ul></details>
      </Card>

      <Dialog open={!!dialog} onClose={close} title={dialog === "delete" ? "Delete your account?" : "Change password"} tone={dialog === "delete" ? "danger" : undefined}
        description={dialog === "delete" ? "Everything is removed at once and cannot be brought back. Enter your password to confirm." : "Other devices have to sign in again."}>
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void confirmDialog(); }}>
          <label className="block text-sm font-medium">Current password<Input className="mt-1" type="password" autoComplete="current-password" value={current} data-autofocus onChange={(e) => setCurrent(e.target.value)} /></label>
          {dialog === "password" && <label className="block text-sm font-medium">New password<Input className="mt-1" type="password" autoComplete="new-password" maxLength={72} value={next} onChange={(e) => setNext(e.target.value)} /><span className="mt-1 block text-xs font-normal text-muted">At least 8 characters.</span></label>}
          {problem && <p role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger-text">{problem}</p>}
          <div className="flex justify-end gap-2"><Button onClick={close}>Cancel</Button><Button type="submit" variant={dialog === "delete" ? "danger" : "primary"} loading={busy === "dialog"} disabled={!current || (dialog === "password" && next.length < 8)}>{dialog === "delete" ? "Delete for good" : "Change password"}</Button></div>
        </form></Dialog>
    </div>
  );
}

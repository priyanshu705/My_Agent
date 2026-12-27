"use client";
import { useCallback, useEffect, useState } from "react";
import { Search } from "lucide-react";
import { api } from "@/lib/api";
import { useStore } from "@/lib/store";
import { fmtDate } from "@/lib/activity";
import { Badge, Button, Card, Input, PageHeader } from "./ui";

type User = { user_id: string; email: string; name: string; plan: string; status: string; created_at: string; subscription_status: string; paid_until: string | null; used: Record<string, number> };
type Page = { users: User[]; steps_today: number; ceiling: number };

/** For the operator of the service: accounts and their use. What people write is not visible here. */
export default function Admin() {
  const toast = useStore((s) => s.toast); const [q, setQ] = useState(""); const [page, setPage] = useState<Page | null>(null); const [busy, setBusy] = useState(false); const [more, setMore] = useState(false);
  const load = useCallback(async (query: string, before = "") => {
    setBusy(true);
    try { const r = await api<Page>(`/api/admin/users?q=${encodeURIComponent(query)}&before=${encodeURIComponent(before)}`); setMore(r.users.length === 50); setPage((p) => (before && p ? { ...r, users: [...p.users, ...r.users] } : r)); }
    catch (e: any) { toast(e?.message || "Could not load the accounts.", true); } finally { setBusy(false); }
  }, [toast]);
  useEffect(() => { void load(""); }, [load]);
  const change = async (u: User, json: object, text: string) => { if (!window.confirm(text)) return; try { await api(`/api/admin/users/${u.user_id}`, { method: "POST", json }); toast("Saved."); await load(q); } catch (e: any) { toast(e?.message || "Could not save.", true); } };
  return (
    <div className="space-y-4">
      <PageHeader title="Administration" subtitle={page ? `${page.steps_today.toLocaleString()} of ${page.ceiling.toLocaleString()} AI steps used by everyone today` : "Accounts and their use"} />
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void load(q); }}><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by email" aria-label="Search by email" /><Button type="submit" icon={Search} loading={busy}>Search</Button></form>
      <Card as="div"><ul className="divide-y divide-line">{(page?.users ?? []).map((u) => (
        <li key={u.user_id} className="flex flex-wrap items-center gap-3 px-4 py-3">
          <div className="min-w-0 flex-1 basis-60"><p className="truncate text-sm font-medium">{u.email}</p><p className="text-xs text-muted">Since {fmtDate(u.created_at)} · today {u.used.messages ?? 0} messages, {u.used.steps ?? 0} steps</p></div>
          <Badge tone={u.status === "active" ? "success" : "danger"}>{u.status}</Badge><Badge tone="info" dot={false}>{u.plan}{u.subscription_status ? ` · ${u.subscription_status}` : ""}</Badge>
          {u.status !== "deleting" && <div className="flex gap-1">
            <Button size="sm" onClick={() => void change(u, { plan: u.plan === "free" ? "pro" : "free" }, `Change ${u.email} to the ${u.plan === "free" ? "pro" : "free"} plan?`)}>{u.plan === "free" ? "Give pro" : "Set free"}</Button>
            <Button size="sm" variant={u.status === "active" ? "danger" : "primary"} onClick={() => void change(u, { status: u.status === "active" ? "suspended" : "active" }, `${u.status === "active" ? "Suspend" : "Reactivate"} ${u.email}?`)}>{u.status === "active" ? "Suspend" : "Reactivate"}</Button></div>}
        </li>))}</ul>{page && page.users.length === 0 && <p className="p-6 text-center text-sm text-muted">No accounts found.</p>}</Card>
      {more && page && <Button loading={busy} onClick={() => void load(q, page.users[page.users.length - 1].created_at)}>Show more</Button>}
    </div>
  );
}

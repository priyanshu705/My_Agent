"use client";
import { useEffect, useMemo, useState } from "react";
import { AlarmClock, Bell, Brain, Check, Clock, History, ListChecks, Pencil, Plus, Search, StickyNote, Trash2, UserRound, X } from "lucide-react";
import { useStore } from "@/lib/store";
import { fmtDate } from "@/lib/activity";
import { Badge, Button, Card, EmptyState, Input, PageHeader, cn } from "./ui";
import ReminderWhen, { DEFAULT_WHEN, minutesFor, type When } from "./ReminderWhen";

function SearchBox({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <div className="relative"><Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
      <Input type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={label} aria-label={label} className="pl-9" /></div>
  );
}
function AddForm({ label, placeholder, onAdd, children, multiline, disabled }: { label: string; placeholder: string; onAdd: (t: string) => Promise<void> | void; children?: React.ReactNode; multiline?: boolean; disabled?: boolean }) {
  const [v, setV] = useState(""); const [busy, setBusy] = useState(false); const toast = useStore((s) => s.toast);
  const submit = async () => { const t = v.trim(); if (!t || busy || disabled) return; setBusy(true); try { await onAdd(t); setV(""); } catch (e: any) { toast(e?.message || "Could not save.", true); } finally { setBusy(false); } };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="flex flex-col gap-2 sm:flex-row sm:items-start">
      {multiline
        ? <textarea value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder} aria-label={label} maxLength={1000} rows={2} className="min-h-[44px] w-full flex-1 rounded-lg border border-control bg-card px-3 py-2.5 text-sm placeholder:text-muted focus:border-primary"onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void submit(); }} />
        : <Input value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder} aria-label={label} maxLength={500} className="flex-1" />}
      {children}
      <Button type="submit" variant="primary" icon={Plus} loading={busy} disabled={!v.trim() || disabled}>Add</Button>
    </form>
  );
}

/** Delete in two clicks: the first turns the button into "Confirm", which resets after 4 s. */
function DeleteButton({ label, onDelete, text = "Delete" }: { label: string; onDelete: () => Promise<void>; text?: string }) {
  const [armed, setArmed] = useState(false); const [busy, setBusy] = useState(false);
  useEffect(() => { if (!armed) return; const t = setTimeout(() => setArmed(false), 4000); return () => clearTimeout(t); }, [armed]);
  return (
    <Button size="sm" variant={armed ? "danger" : "ghost"} icon={Trash2} loading={busy} aria-label={armed ? `Confirm: ${label}` : label}
      onClick={async () => { if (!armed) { setArmed(true); return; } setBusy(true); try { await onDelete(); } finally { setBusy(false); setArmed(false); } }}>
      <span className={armed ? "" : "sr-only sm:not-sr-only"}>{armed ? "Confirm" : text}</span></Button>
  );
}

/** Runs a memory edit and shows the server's answer (or its error) as a toast. */
function useEdit() {
  const { edit, toast } = useStore();
  return async (path: string, method: "POST" | "DELETE", opts?: { json?: unknown; expect?: string }, ok?: string) => {
    try { const m = await edit(path, method, opts); if (ok || m) toast(ok || m); return true; }
    catch (e: any) { toast(e?.message || "Could not save the change.", true); return false; }
  };
}

export function Notes() {
  const { dash, addNote, memory, loadMemory, mode } = useStore(); const [q, setQ] = useState(""); const run = useEdit();
  useEffect(() => { void loadMemory(); }, [loadMemory]);
  const list = useMemo(() => dash.notes.filter((n) => n.text.toLowerCase().includes(q.trim().toLowerCase())), [dash.notes, q]);
  const total = memory?.counts.notes ?? dash.notes.length;
  return (
    <div>
      <PageHeader title="Notes" subtitle={`${total} saved ${mode === "local" ? "on this PC" : "in your cloud database"}`} />
      <Card className="mb-4 p-4"><AddForm label="New note" placeholder="Write a note… (Ctrl+Enter to save)" multiline onAdd={addNote} /></Card>
      <div className="mb-3"><SearchBox value={q} onChange={setQ} label="Search notes" /></div>
      {list.length === 0 ? <Card><EmptyState icon={StickyNote} title={q ? "No notes match your search" : "No notes yet"} hint={q ? "Try different words." : "Add one above, or say “note karo …” to the assistant."} /></Card> : (
        <ul className="grid gap-3 sm:grid-cols-2">{list.map((n, i) => (
          <li key={n.i ?? i}><Card as="article" className="flex h-full flex-col p-4"><p className="flex-1 whitespace-pre-wrap break-words text-sm">{n.text}</p>
            <div className="mt-3 flex items-center justify-between gap-2"><p className="text-xs text-muted">{n.at ? `Created ${fmtDate(n.at)}` : "Date not recorded"}</p>
              {n.i !== undefined && <DeleteButton label={`Delete note: ${n.text.slice(0, 40)}`} onDelete={async () => { await run(`/api/notes/${n.i}`, "DELETE", { expect: n.text }, "Note deleted."); }} />}</div></Card></li>))}</ul>)}
      {total > dash.notes.length && !q && <p className="mt-3 text-xs text-muted">Showing the {dash.notes.length} most recent of {total} notes — the backend returns only the latest ones.</p>}
    </div>
  );
}

export function Tasks() {
  const { dash, addTodo, toggleTodo } = useStore(); const [tab, setTab] = useState<"pending" | "done">("pending"); const run = useEdit(); const [clearing, setClearing] = useState(false);
  const pending = dash.todos.filter((t) => !t.done), done = dash.todos.filter((t) => t.done); const list = tab === "pending" ? pending : done;
  return (
    <div>
      <PageHeader title="Tasks" subtitle={`${pending.length} pending · ${done.length} completed`} />
      <Card className="mb-4 p-4"><AddForm label="New task" placeholder="Add a task" onAdd={addTodo} /></Card>
      <div role="group" aria-label="Task filter" className="mb-3 inline-flex rounded-lg border border-line bg-card p-1">
        {([["pending", `Pending (${pending.length})`], ["done", `Completed (${done.length})`]] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => setTab(k)} aria-pressed={tab === k} className={cn("min-h-[40px] [@media(pointer:coarse)]:min-h-[44px] rounded-md px-3.5 text-sm font-medium", tab === k ? "bg-primary text-white" : "text-muted hover:text-ink")}>{l}</button>))}
      </div>
      {tab === "done" && done.length > 0 && <Button size="sm" variant="secondary" icon={Trash2} loading={clearing} className="mb-3 ml-2"
        onClick={async () => { setClearing(true); await run("/api/todos/clear_done", "POST"); setClearing(false); }}>Clear completed</Button>}
      {list.length === 0 ? <Card><EmptyState icon={ListChecks} title={tab === "pending" ? "No pending tasks" : "Nothing completed yet"} hint={tab === "pending" ? "Add a task above or ask the assistant." : "Completed tasks show up here."} /></Card> : (
        <Card as="div" className="divide-y divide-line">{list.map((t) => (
          <div key={t.i} className="flex items-start gap-3 px-4 py-3">
            {/* 44 px target around a 32 px box */}
            <button type="button" role="checkbox" aria-checked={t.done} aria-label={`${t.done ? "Mark pending" : "Mark complete"}: ${t.task}`} onClick={() => void toggleTodo(t.i)}
              className="-m-1.5 grid h-11 w-11 shrink-0 place-items-center rounded-md"><span className={cn("grid h-8 w-8 place-items-center rounded-md border", t.done ? "border-primary bg-primary text-white" : "border-control bg-card")}>{t.done && <Check size={15} aria-hidden />}</span></button>
            <div className="min-w-0 flex-1"><p className={cn("break-words text-sm", t.done && "text-muted line-through")}>{t.task}</p><p className="text-xs text-muted">{t.at ? `Created ${fmtDate(t.at)}` : ""}</p></div>
            <DeleteButton label={`Delete task: ${t.task}`} onDelete={async () => { await run(`/api/todos/${t.i}`, "DELETE", { expect: t.task }, "Task deleted."); }} />
          </div>))}</Card>)}
      <p className="mt-3 text-xs text-muted">Due dates are not supported by the backend yet, so tasks only show when they were created.</p>
    </div>
  );
}

export function Reminders() {
  const { dash, addReminder, mode } = useStore(); const [whenSet, setWhen] = useState<When>(DEFAULT_WHEN); const run = useEdit();
  const now = Date.now(); const t = (r: { due: string }) => new Date(r.due).getTime();
  const upcoming = dash.reminders.filter((r) => t(r) > now), due = dash.reminders.filter((r) => !(t(r) > now));
  const when = (r: { due: string }) => isNaN(t(r)) ? r.due : new Date(t(r)).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const Row = ({ r, tone }: { r: { i?: number; text: string; due: string }; tone: "info" | "warning" }) => (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3"><span className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-lg", tone === "warning" ? "bg-warning-soft text-warning-text" : "bg-primary-soft text-primary-text")}>{tone === "warning" ? <Bell size={16} aria-hidden /> : <Clock size={16} aria-hidden />}</span>
      <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{r.text}</p><p className="text-xs text-muted">{when(r)}</p></div><Badge tone={tone}>{tone === "warning" ? "Due" : "Upcoming"}</Badge>
      {r.i !== undefined && <div className="flex gap-1">
        <Button size="sm" variant="ghost" icon={AlarmClock} aria-label={`Snooze 10 minutes: ${r.text}`} onClick={() => void run(`/api/reminders/${r.i}/snooze`, "POST", { json: { minutes: 10 }, expect: r.text })}><span className="sr-only sm:not-sr-only">Snooze 10 min</span></Button>
        <DeleteButton text="Cancel" label={`Cancel reminder: ${r.text}`} onDelete={async () => { await run(`/api/reminders/${r.i}`, "DELETE", { expect: r.text }, "Reminder cancelled."); }} /></div>}</li>);
  return (
    <div>
      <PageHeader title="Reminders" subtitle={`${upcoming.length} upcoming · ${due.length} due`} />
      <Card className="mb-4 space-y-3 p-4"><AddForm label="New reminder" placeholder="Remind me to…" disabled={minutesFor(whenSet) === null}
        onAdd={async (txt) => { const mins = minutesFor(whenSet); if (mins !== null) await addReminder(txt, mins); }} />
        <ReminderWhen id="rem-when" value={whenSet} onChange={setWhen} /></Card>
      {due.length > 0 && <><h2 className="mb-2 text-sm font-semibold">Due now</h2><Card as="div" className="mb-5"><ul className="divide-y divide-line">{due.map((r, i) => <Row key={i} r={r} tone="warning" />)}</ul></Card></>}
      <h2 className="mb-2 text-sm font-semibold">Upcoming</h2>
      {upcoming.length === 0 ? <Card><EmptyState icon={Bell} title="No upcoming reminders" hint="Add one above, or say “10 minute baad yaad dilana”." /></Card> : <Card as="div"><ul className="divide-y divide-line">{upcoming.map((r, i) => <Row key={i} r={r} tone="info" />)}</ul></Card>}
      <p className="mt-3 text-xs text-muted">Fired and cancelled reminders are not listed. Snooze moves a reminder to 10 minutes from now. {mode === "local" ? "When no page is open, Windows shows the reminder on the PC." : "Reminders appear on open pages. When none is open, the PC shows them while its agent is connected."}</p>
    </div>
  );
}

function FactRow({ f, editable }: { f: { id: number; text: string }; editable: boolean }) {
  const run = useEdit(); const [editing, setEditing] = useState(false); const [v, setV] = useState(f.text); const [busy, setBusy] = useState(false);
  const save = async () => { const t = v.trim(); if (!t || t === f.text) { setEditing(false); return; } setBusy(true);
    if (await run(`/api/facts/${f.id}`, "POST", { json: { text: t, expect: f.text } }, "Updated.")) setEditing(false); setBusy(false); };
  return (
    <li className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
      <Brain size={16} className="shrink-0 text-primary-text" aria-hidden />
      {editing ? <form className="flex min-w-0 flex-1 flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <Input value={v} onChange={(e) => setV(e.target.value)} maxLength={300} aria-label="Edit fact" className="min-w-[12rem] flex-1" autoFocus onKeyDown={(e) => { if (e.key === "Escape") { setV(f.text); setEditing(false); } }} />
          <Button type="submit" size="sm" variant="primary" icon={Check} loading={busy}>Save</Button>
          <Button size="sm" variant="ghost" icon={X} onClick={() => { setV(f.text); setEditing(false); }}>Cancel</Button></form>
        : <span className="min-w-0 flex-1 break-words">{f.text}</span>}
      {editable && !editing && <div className="flex gap-1">
        <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit fact: ${f.text}`} onClick={() => { setV(f.text); setEditing(true); }}><span className="sr-only sm:not-sr-only">Edit</span></Button>
        <DeleteButton label={`Forget fact: ${f.text}`} text="Forget" onDelete={async () => { await run(`/api/facts/${f.id}`, "DELETE", { expect: f.text }, "Forgotten."); }} /></div>}
    </li>
  );
}

function ProfileForm({ profile, fields }: { profile: Record<string, string>; fields: Record<string, string> }) {
  const run = useEdit(); const [vals, setVals] = useState(profile); const [busy, setBusy] = useState(false);
  useEffect(() => setVals(profile), [profile]);
  const changed = Object.keys(fields).filter((k) => (vals[k] ?? "").trim() !== (profile[k] ?? ""));
  const label = (k: string) => k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const save = async () => { setBusy(true); let ok = 0;
    for (const k of changed) if (await run("/api/profile", "POST", { json: { field: k, value: (vals[k] ?? "").trim() } })) ok++;
    setBusy(false); if (ok) useStore.getState().toast(`Saved ${ok} detail${ok > 1 ? "s" : ""}.`); };
  return (
    <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="grid gap-3 sm:grid-cols-2">{Object.entries(fields).map(([k, hint]) => (
        <label key={k} className="block text-sm"><span className="mb-1 block font-medium">{label(k)}</span>
          <Input value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} placeholder={hint} maxLength={200} autoComplete="off" /></label>))}</div>
      <div className="mt-3 flex flex-wrap items-center gap-3"><Button type="submit" variant="primary" icon={Check} loading={busy} disabled={!changed.length}>Save details</Button>
        <p className="text-xs text-muted">Used to fill booking and delivery forms; you still check and pay yourself. Passwords, PINs, card/UPI and ID numbers are never stored. Clear a box to remove it.</p></div>
    </form>
  );
}

export function MemoryView() {
  const { memory, memoryUnsupported, loadMemory, go, set } = useStore(); const [q, setQ] = useState(""); const run = useEdit();
  const [tab, setTab] = useState<"facts" | "profile" | "summaries">("facts"); const [clearing, setClearing] = useState(false);
  useEffect(() => { void loadMemory(); }, [loadMemory]);
  const facts = (memory?.facts ?? []).filter((f) => f.text.toLowerCase().includes(q.trim().toLowerCase()));
  const editable = !!memory?.editable;
  type Tab = "facts" | "profile" | "summaries";
  const tabs: [Tab, string, typeof Brain][] = [["facts", `Facts (${memory?.counts.facts ?? 0})`, Brain],
    ...(editable ? [["profile", "Booking profile", UserRound], ["summaries", `Past chats (${memory?.summaries.length ?? 0})`, History]] as [Tab, string, typeof Brain][] : [])];
  return (
    <div>
      <PageHeader title="Saved memory" subtitle="What the assistant remembers about you and uses in every conversation."
        actions={<Button variant="primary" size="sm" icon={Brain} onClick={() => { set({ draft: "Remember that " }); go("chat"); }}>Teach the assistant</Button>} />
      {memoryUnsupported ? <Card><EmptyState icon={Brain} title="Not available on this backend" hint="This backend does not share its saved memory. Update it, or connect to the PC agent." /></Card> : memory === null ? <p className="py-8 text-center text-sm text-muted" role="status">Loading…</p> : (<>
        <div className="mb-3 grid grid-cols-3 gap-2 text-center">{[["Facts", memory.counts.facts], ["Notes", memory.counts.notes], ["Open tasks", memory.counts.todos_open]].map(([l, n]) => <Card as="div" key={String(l)} className="p-3"><p className="text-xl font-semibold">{n as number}</p><p className="text-xs text-muted">{l as string}</p></Card>)}</div>
        {tabs.length > 1 && <div role="tablist" aria-label="Memory sections" className="mb-3 inline-flex flex-wrap rounded-lg border border-line bg-card p-1">
          {tabs.map(([k, l, Icon]) => <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cn("inline-flex min-h-[40px] items-center gap-1.5 rounded-md px-3.5 text-sm font-medium [@media(pointer:coarse)]:min-h-[44px]", tab === k ? "bg-primary text-white" : "text-muted hover:text-ink")}><Icon size={15} aria-hidden />{l}</button>)}</div>}

        {tab === "facts" && <>
          {editable && <Card className="mb-3 p-4"><AddForm label="New fact" placeholder="e.g. My sister Riya lives in Pune" onAdd={async (t) => { await run("/api/facts", "POST", { json: { text: t } }); }} /></Card>}
          <div className="mb-3"><SearchBox value={q} onChange={setQ} label="Search saved memory" /></div>
          {facts.length === 0 ? <Card><EmptyState icon={Brain} title={q ? "Nothing matches" : "Nothing remembered yet"} hint={q ? "Try different words." : "Add a fact above, or say “yaad rakhna ki …”."} /></Card> : (
            <Card as="div"><ul className="divide-y divide-line">{facts.map((f) => <FactRow key={`${f.id}:${f.text}`} f={f} editable={editable} />)}</ul></Card>)}
          {!editable && <p className="mt-3 text-xs text-muted">This backend lists memory read-only. To add or change a fact, tell the assistant in chat.</p>}
        </>}

        {tab === "profile" && <Card className="p-4"><ProfileForm profile={memory.profile} fields={memory.profileFields} /></Card>}

        {tab === "summaries" && <>
          {memory.summaries.length === 0 ? <Card><EmptyState icon={History} title="No past chats saved" hint="When you start a new chat, a 2–3 line summary of the old one is kept here so the assistant remembers it." /></Card> : <>
            <Card as="div"><ul className="divide-y divide-line">{memory.summaries.map((x) => (
              <li key={x.id} className="flex items-start gap-3 px-4 py-3 text-sm"><div className="min-w-0 flex-1"><p className="break-words">{x.text}</p>{x.at && <p className="mt-1 text-xs text-muted">{fmtDate(x.at)}</p>}</div>
                <DeleteButton label={`Delete summary: ${x.text.slice(0, 40)}`} onDelete={async () => { await run(`/api/summaries/${x.id}`, "DELETE", undefined, "Deleted."); }} /></li>))}</ul></Card>
            <Button size="sm" variant="secondary" icon={Trash2} loading={clearing} className="mt-3" onClick={async () => { setClearing(true); await run("/api/summaries", "DELETE", undefined, "All chat summaries cleared."); setClearing(false); }}>Clear all summaries</Button></>}
        </>}
      </>)}
    </div>
  );
}

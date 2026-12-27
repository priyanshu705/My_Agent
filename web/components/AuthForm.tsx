"use client";
import { useState, type ReactNode } from "react";
import { ArrowRight, MailCheck } from "lucide-react";
import { useStore } from "@/lib/store";
import { api } from "@/lib/api";
import Orb from "./Orb";
import { Button, Card, Input } from "./ui";

type Mode = "in" | "up" | "forgot" | "reset" | "sent";
const TITLE: Record<Mode, string> = { in: "Sign in", up: "Create your account", forgot: "Forgot your password?", reset: "Choose a new password", sent: "Check your email" };

/** Sign-in for the service with accounts: sign up, sign in, forgotten password, and the new password after the email link. */
export default function AuthForm() {
  const { useToken, loginError, recovery } = useStore();
  const [mode, setMode] = useState<Mode>(recovery ? "reset" : "in");
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [name, setName] = useState("");
  const [terms, setTerms] = useState(false); const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [note, setNote] = useState("");
  const go = (m: Mode) => { setMode(m); setError(""); setPassword(""); useStore.setState({ loginError: "" }); };
  const problem = error || loginError;

  const submit = async () => {
    if (busy) return;
    if (mode === "up" && !terms) { setError("Please accept the terms and the privacy policy."); return; }
    if ((mode === "up" || mode === "reset") && password.length < 8) { setError("The password needs at least 8 characters."); return; }
    setBusy(true); setError(""); useStore.setState({ loginError: "" });
    try {
      const post = (path: string, json: unknown) => api<{ token?: string; message?: string; claim?: string }>("/api/auth/" + path, { method: "POST", json, timeout: 30000 });
      if (mode === "in") await useToken((await post("login", { email: email.trim(), password })).token!);
      else if (mode === "reset") { await useToken((await post("reset", { access_token: recovery, password })).token!); useStore.setState({ recovery: "" }); }
      else {
        const r = mode === "up" ? await post("signup", { email: email.trim(), password, name: name.trim(), accept_terms: terms }) : await post("forgot", { email: email.trim() });
        if (r.claim) try { localStorage.setItem("claim", r.claim); } catch {}
        setNote(r.message || ""); go("sent");
      }
    } catch (e: any) { setError(e?.message || "That did not work. Please try again."); }
    finally { setBusy(false); }
  };
  const link = (to: Mode, text: ReactNode) => <button type="button" onClick={() => go(to)} className="min-h-[44px] px-1 font-medium text-primary-text underline-offset-2 hover:underline">{text}</button>;

  return (
    <main id="main" className="grid min-h-dvh place-items-center overflow-y-auto bg-bg px-4 py-8">
      <Card as="div" className="w-full max-w-sm p-7 shadow-pop">
        <div className="grid place-items-center"><Orb size={88} state="idle" label="My Agent" /></div>
        <h1 className="mt-3 text-center text-2xl font-semibold tracking-tight">{TITLE[mode]}</h1>
        {mode === "reset" && <p className="mt-1 text-center text-sm text-muted">Your email address is confirmed.</p>}
        {mode === "sent" ? (
          <div className="mt-4 space-y-4 text-center"><MailCheck className="mx-auto text-primary-text" size={32} aria-hidden /><p role="status" className="text-sm text-muted">{note}</p>{link("in", "Back to sign in")}</div>
        ) : (
          <form noValidate className="mt-5 space-y-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
            {mode === "up" && <label className="block text-sm font-medium">Your name <span className="font-normal text-muted">(optional)</span>
              <Input className="mt-1" value={name} maxLength={60} autoComplete="name" onChange={(e) => setName(e.target.value)} /></label>}
            {mode !== "reset" && <label className="block text-sm font-medium">Email address
              <Input className="mt-1" type="email" required autoFocus value={email} maxLength={254} autoComplete="email" onChange={(e) => setEmail(e.target.value)} aria-invalid={!!problem} aria-describedby={problem ? "auth-err" : undefined} /></label>}
            {mode !== "forgot" && <div>
              <label className="block text-sm font-medium" htmlFor="auth-pw">{mode === "reset" ? "New password" : "Password"}</label>
              <div className="mt-1 flex gap-2"><Input id="auth-pw" type={show ? "text" : "password"} required value={password} maxLength={72} autoComplete={mode === "in" ? "current-password" : "new-password"} onChange={(e) => setPassword(e.target.value)} aria-invalid={!!problem} aria-describedby={mode === "in" ? undefined : "auth-hint"} />
                <Button size="sm" onClick={() => setShow(!show)} aria-pressed={show} aria-label={show ? "Hide password" : "Show password"}>{show ? "Hide" : "Show"}</Button></div>
              {mode !== "in" && <p id="auth-hint" className="mt-1 text-xs text-muted">At least 8 characters. A few unrelated words work well.</p>}
            </div>}
            {mode === "up" && <label className="flex min-h-[44px] items-center gap-3 text-sm"><input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="h-6 w-6 shrink-0 accent-primary" />
              <span>I accept the <a className="text-primary-text underline" href="/terms" target="_blank" rel="noreferrer">terms</a> and the <a className="text-primary-text underline" href="/privacy" target="_blank" rel="noreferrer">privacy policy</a>.</span></label>}
            {problem && <p id="auth-err" role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger-text">{problem}</p>}
            <Button type="submit" variant="primary" size="lg" className="w-full" loading={busy} disabled={(mode !== "reset" && !email.trim()) || (mode !== "forgot" && !password)}>
              {mode === "in" ? "Sign in" : mode === "up" ? "Create account" : mode === "forgot" ? "Send me a link" : "Save password"} <ArrowRight size={16} aria-hidden /></Button>
          </form>
        )}
        {mode === "in" && <div className="mt-3 flex flex-wrap justify-between text-sm">{link("up", "Create an account")}{link("forgot", "Forgot password?")}</div>}
        {(mode === "up" || mode === "forgot" || mode === "reset") && <div className="mt-3 text-center text-sm">{link("in", "Back to sign in")}</div>}
      </Card>
    </main>
  );
}

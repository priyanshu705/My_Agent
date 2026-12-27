// The service with accounts, from sign-up to deletion, in a real browser against a real backend (see tests/stack).
// env: UI_URL (the Next.js server), MAIL_URL (the test mailbox), PAY_URL (the payment stand-in), API (backend, for the webhook), PAIR (command that connects a PC)
const { chromium } = require("playwright"); const { execSync, spawn } = require("child_process");
const { collector } = require("./lib"); const R = collector(); const { check } = R;
const URL_ = process.env.UI_URL, MAIL = process.env.MAIL_URL, PAY = process.env.PAY_URL, API = process.env.API, run = Date.now() % 1e7;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const link = async (to, n = 1) => { for (let i = 0; i < 80; i++) { const m = (await (await fetch(MAIL)).json()).filter((x) => x.to === to); if (m.length >= n) return m[m.length - 1].body.match(/href="([^"]+)"/)[1].replace(/&amp;/g, "&"); await sleep(150); } throw new Error("no email for " + to); };

(async () => {
  const b = await chromium.launch(); const errors = [];
  const fresh = async () => { const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } }); await ctx.addInitScript(() => { if (!localStorage.getItem("settings")) localStorage.setItem("settings", JSON.stringify({ speak: false })); });
    const p = await ctx.newPage(); p.on("pageerror", (e) => errors.push(String(e))); p.on("console", (m) => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text())); p.on("dialog", (d) => d.accept()); return p; };
  const nav = async (p, n) => { await p.getByRole("navigation", { name: "Main" }).getByRole("button", { name: n, exact: true }).click(); await p.waitForTimeout(500); };
  const say = async (p, t) => { const ta = p.getByLabel("Message to the assistant"); await ta.fill(t); await ta.press("Enter"); };
  const shell = (p) => p.getByRole("navigation", { name: "Main" }).waitFor({ timeout: 15000 });
  const signUp = async (p, email, pw, name) => {
    await p.goto(URL_); await p.getByRole("button", { name: "Create an account" }).click();
    await p.getByLabel(/Your name/).fill(name); await p.getByLabel("Email address").fill(email); await p.getByLabel("Password", { exact: true }).fill(pw);
    return p.getByRole("button", { name: "Create account" });
  };

  R.section("Accounts");
  const A = `a${run}@example.com`, B = `b${run}@example.com`, PW = "Correct-Horse-9";
  const a = await fresh(); let go = await signUp(a, A, PW, "Asha"); await go.click();
  check("the terms must be accepted", await a.locator("#auth-err").getByText(/accept the terms/).isVisible());
  await a.getByRole("checkbox").check(); await go.click(); await a.getByRole("heading", { name: "Check your email" }).waitFor();
  check("after signing up the page says to check the email", true);
  const early = await fresh(); await early.goto(URL_); await early.getByLabel("Email address").fill(A); await early.getByLabel("Password", { exact: true }).fill(PW); await early.getByRole("button", { name: "Sign in", exact: true }).click();
  await early.locator("#auth-err").waitFor(); check("without the email link nobody gets in", /confirm your email/i.test(await early.locator("#auth-err").innerText()));
  await sleep(1200); await a.goto(await link(A)); await shell(a);
  check("the email link signs in", await a.getByRole("heading", { level: 1, name: /Asha/ }).waitFor({ timeout: 8000 }).then(() => true, () => false));
  check("the proof is gone from the address bar", !/access_token/.test(a.url()));
  await nav(a, "Notes"); await a.getByLabel("New note").fill("private of Asha"); await a.getByRole("button", { name: "Add" }).click(); await a.getByText("private of Asha").first().waitFor();
  await nav(a, "Chat"); await say(a, "hello there"); await a.getByText("You said hello there").first().waitFor({ timeout: 15000 }); check("chat answers", true);

  R.section("A second person at the same browser");
  await nav(a, "Account"); await a.getByRole("button", { name: /Sign out ·/ }).click(); await a.getByRole("heading", { name: "Sign in" }).waitFor();
  go = await signUp(a, B, PW, "Bilal"); await a.getByRole("checkbox").check(); await go.click(); await a.getByRole("heading", { name: "Check your email" }).waitFor(); await a.goto(await link(B)); await shell(a); await a.waitForTimeout(1200);
  let seen = await a.locator("body").innerText(); for (const v of ["Notes", "Chat", "Memory"]) { await nav(a, v); await a.waitForTimeout(500); seen += await a.locator("body").innerText(); }
  check("nothing of the first person is visible", !/Asha|hello there/.test(seen));
  check("a normal account has no administration", (await a.getByRole("button", { name: "Administration" }).count()) === 0);

  R.section("Connecting a PC");
  await nav(a, "Account"); await a.getByRole("button", { name: "Connect a PC" }).click(); const code = (await a.getByTestId("pair-code").innerText()).match(/[A-Z0-9]{4}-[A-Z0-9]{4}/)[0];
  const out = execSync(process.env.PAIR.replace("CODE", code), { shell: "/bin/bash" }).toString(); check("the PC program accepts the code", out.includes(B), out);
  const pc = spawn("/bin/bash", ["-c", process.env.PCRUN], { detached: true, stdio: "ignore" });
  await a.getByRole("button", { name: "Done" }).click(); await a.getByText(/last seen/).waitFor({ timeout: 25000 }).catch(async () => { await nav(a, "Overview"); await nav(a, "Account"); });
  await nav(a, "Chat"); await a.getByText("PC online").first().waitFor({ timeout: 40000 }); check("the page shows the PC as online", true);
  await say(a, "pc please note from the phone"); await a.getByText(/PC says|Done:/).first().waitFor({ timeout: 45000 }); check("a task runs on the PC with the service's AI, and the answer comes back", true);
  await say(a, "pc close nosuchapp"); await a.getByRole("alertdialog").waitFor({ timeout: 45000 }); check("a risky PC action asks on the phone first", /close nosuchapp/.test(await a.getByRole("alertdialog").innerText()));
  await a.getByRole("alertdialog").getByRole("button", { name: "Cancel" }).click(); await a.getByRole("alertdialog").waitFor({ state: "hidden" }); await sleep(3000);
  await nav(a, "Account"); await a.getByRole("button", { name: /^Remove / }).click(); await a.getByText("The PC is removed.").waitFor(); check("a PC can be removed", (await a.getByRole("button", { name: /^Remove / }).count()) === 0);
  try { process.kill(-pc.pid); } catch {}

  R.section("Paying");
  let pay = ""; await a.route("https://pay.example/**", (r) => { pay = r.request().url(); return r.fulfill({ contentType: "text/html", body: "<h1>pay</h1>" }); });
  await a.getByRole("button", { name: /Get Pro/ }).click(); await a.getByRole("heading", { name: "pay" }).waitFor(); const sub = pay.split("/").pop(); check("the button opens the payment page", /^sub_/.test(sub));
  const hook = await (await fetch(`${PAY}/_paid/${sub}`, { method: "POST", body: JSON.stringify({ hook: API + "/api/billing/webhook" }) })).json(); await a.goto(URL_); await shell(a); await nav(a, "Account");
  check("after paying the plan is Pro", hook.webhook === 200 && await a.getByText("Your plan: Pro").waitFor({ timeout: 20000 }).then(() => true, () => false));
  await a.getByRole("button", { name: "Stop subscription" }).click(); await a.getByText(/ends with the time/).waitFor(); check("stopping keeps the paid time", await a.getByText("Your plan: Pro").isVisible());

  R.section("Password and deletion");
  const f = await fresh(); await f.goto(URL_); await f.getByRole("button", { name: "Forgot password?" }).click(); await f.getByLabel("Email address").fill(A); await f.getByRole("button", { name: "Send me a link" }).click(); await f.getByRole("heading", { name: "Check your email" }).waitFor();
  let mail = ""; for (let i = 0; i < 40 && !/recovery/.test(mail); i++) { mail = await link(A); await sleep(200); } await f.goto(mail); await f.getByRole("heading", { name: "Choose a new password" }).waitFor();
  await f.getByLabel("New password").fill("Brand-New-Pass-5"); await f.getByRole("button", { name: "Save password" }).click(); await shell(f); await nav(f, "Notes"); check("a new password by email signs in, with the old data", await f.getByText("private of Asha").first().isVisible());
  await nav(a, "Account"); await a.getByRole("button", { name: "Delete account" }).click(); const dlg = a.getByRole("dialog"); await dlg.getByLabel("Current password").fill("wrong"); await dlg.getByRole("button", { name: "Delete for good" }).click(); await dlg.getByRole("alert").waitFor(); check("deleting needs the right password", true);
  await dlg.getByLabel("Current password").fill(PW); await dlg.getByRole("button", { name: "Delete for good" }).click(); await a.getByText(/have been deleted/).waitFor({ timeout: 20000 }); check("the account is deleted and the page says so", true);
  await a.reload(); await a.getByRole("heading", { name: "Sign in" }).waitFor(); await a.getByLabel("Email address").fill(B); await a.getByLabel("Password", { exact: true }).fill(PW); await a.getByRole("button", { name: "Sign in", exact: true }).click(); await a.locator("#auth-err").waitFor(); const no = await a.locator("#auth-err").innerText(); check("a deleted account cannot sign in", /not correct/.test(no), no);

  R.section("Pages and accessibility");
  const axe = require("fs").readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
  const audit = async (p, name) => { if (process.env.SHOTS) await p.screenshot({ path: `${process.env.SHOTS}/${name.replace(" ", "-")}.png`, fullPage: true }); await p.evaluate(axe); const v = await p.evaluate(() => axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] }).then((r) => r.violations.map((x) => x.id + ": " + x.nodes[0].html.slice(0, 90)))); check(`accessibility: ${name}`, v.length === 0, v.join(" | ")); };
  await audit(a, "sign in"); await a.getByRole("button", { name: "Create an account" }).click(); await audit(a, "sign up"); await nav(f, "Account"); await audit(f, "account");
  for (const path of ["terms", "privacy"]) { const p = await fresh(); await p.goto(URL_ + path); await audit(p, path); }
  const m = await fresh(); await m.setViewportSize({ width: 320, height: 640 }); await m.goto(URL_); await m.getByRole("button", { name: "Create an account" }).click(); check("sign up fits a small phone", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await f.setViewportSize({ width: 320, height: 640 }); await f.waitForTimeout(300); check("the account page fits a small phone", await f.evaluate(() => document.getElementById("main").scrollWidth <= innerWidth));
  check("no errors on any page", errors.length === 0, errors.join(" | "));
  await b.close(); const bad = R.rows.filter((r) => !r.pass); console.log(`${R.rows.length - bad.length}/${R.rows.length} passed`); process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error("HARNESS ERROR", e); process.exit(2); });

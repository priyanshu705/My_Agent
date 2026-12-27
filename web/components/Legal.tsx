import type { ReactNode } from "react";

const NAME = process.env.NEXT_PUBLIC_COMPANY || "[operator name]", MAIL = process.env.NEXT_PUBLIC_SUPPORT_EMAIL || "[support email]", PLACE = process.env.NEXT_PUBLIC_ADDRESS || "[postal address]";
export const operator = { NAME, MAIL, PLACE };
const DRAFT = NAME.startsWith("[") || MAIL.startsWith("[") || PLACE.startsWith("[");

export default function Legal({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main id="main" className="mx-auto min-h-dvh max-w-2xl bg-bg px-5 py-10 text-[15px] leading-relaxed [&_h2]:mt-7 [&_h2]:text-lg [&_h2]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_p]:mt-2 [&_ul]:mt-2 [&_ul]:space-y-1">
      <a href="/" className="text-sm font-medium text-primary-text underline">Back to My Agent</a>
      <h1 className="mt-4 text-2xl font-semibold">{title}</h1>
      <p className="text-sm text-muted">Version 2027-01 · {NAME}, {PLACE} · {MAIL}</p>
      {DRAFT && <p role="note" className="rounded-lg bg-warning-soft px-3 py-2 text-sm text-warning-text">Draft. The operator’s details are missing, and a lawyer has not checked this text.</p>}
      {children}
    </main>
  );
}

import type { Metadata } from "next";
import Legal, { operator } from "@/components/Legal";

export const metadata: Metadata = { title: "Privacy · My Agent" };
export default function Privacy() {
  return (
    <Legal title="Privacy policy">
      <h2>What we store</h2><ul><li>Your email address, name and time zone. Your password is kept only as a hash by our sign-in service.</li><li>Your chats, notes, tasks, reminders, remembered facts, chat summaries and booking details.</li><li>If you connect Google: an encrypted access key. We do not copy your mail or calendar; short parts of answers stay in the chat.</li><li>For safety: sign-ins and account changes with the IP address, for up to 400 days. How much you use each day.</li></ul>
      <h2>Who receives it</h2><ul><li>Hosting and database: Vercel and Supabase.</li><li>The AI provider (Google Gemini or the provider we name on request) receives your message, the recent chat, remembered facts and tool results, to write the answer.</li><li>Payments: Razorpay. We never see your card.</li><li>Speech: your browser may send your voice to its maker. Weather: Open-Meteo receives the city.</li><li>We do not sell data and do not use it for advertising.</li></ul>
      <h2>Google data</h2><p>Use of information received from Google APIs follows the Google API Services User Data Policy, including its Limited Use requirements. It is used only to answer you, never for advertising, and nobody here reads it.</p>
      <h2>How long</h2><ul><li>Until you delete it. Finished PC tasks are removed after 30 days.</li><li>When you delete your account, everything is removed at once, and from backups within 30 days.</li></ul>
      <h2>Your rights</h2><p>You can see, correct, download and delete your data yourself in the app. For questions or complaints write to {operator.MAIL}. You can also contact your data protection authority.</p>
      <h2>If something goes wrong</h2><p>If personal data is ever exposed, we tell the people affected and the authority without delay.</p>
    </Legal>
  );
}

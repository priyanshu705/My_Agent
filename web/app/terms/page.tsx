import type { Metadata } from "next";
import Legal, { operator } from "@/components/Legal";

export const metadata: Metadata = { title: "Terms · My Agent" };
export default function Terms() {
  return (
    <Legal title="Terms of use">
      <h2>What the service is</h2><p>My Agent is an assistant that answers questions, keeps notes and reminders, and can carry out tasks on a PC that you connect yourself.</p>
      <h2>Your account</h2><ul><li>You must be at least 18 years old.</li><li>Keep your password and pairing codes to yourself. You are responsible for what happens with your account.</li><li>One person per account.</li></ul>
      <h2>What the assistant does for you</h2><ul><li>It can be wrong. Check important information, prices, dates and recipients.</li><li>It asks before it sends, buys, books or deletes. What you confirm is done in your name.</li><li>Automating other companies’ websites and apps, such as WhatsApp, shops or booking sites, may be against their rules, and they may block your account there. You decide whether to use it.</li></ul>
      <h2>Not allowed</h2><ul><li>Bulk or unwanted messages, fraud, or access to accounts that are not yours.</li><li>Getting around limits, attacking the service, or reselling it.</li></ul>
      <h2>Plans and payment</h2><ul><li>Limits of each plan are shown on your account page and can change with notice.</li><li>Paid plans renew until you stop them. After stopping, the plan stays until the end of the time you have paid for.</li></ul>
      <h2>Ending it</h2><p>You can delete your account at any time. We may suspend an account that breaks these terms or endangers the service.</p>
      <h2>Liability</h2><p>The service is provided as it is. As far as the law allows, we are not liable for indirect losses, or for actions you have confirmed. Rights that the law gives you as a consumer are not affected.</p>
      <h2>Contact</h2><p>{operator.MAIL}</p>
    </Legal>
  );
}

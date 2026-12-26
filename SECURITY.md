# Security

**Found a problem?** Please do not open a public issue. Use GitHub's private form: Security tab, "Report a vulnerability".

## Who this is for
One person, on their own Windows PC, with their own cloud account. It is not built for several users: everyone who knows the PIN can do everything.

## What protects you
- The app's own page on the PC needs no PIN. Every other device needs it, over an encrypted link. Wrong PINs lock out.
- Sending, paying, booking, typing, closing apps, inviting guests and buttons the agent does not recognise always ask first. An answer works once and for 30 minutes.
- Mail, chats, web pages and copied text are treated as untrusted. After reading them, opening an unknown website asks first.
- The agent never types passwords, card numbers, PINs or OTPs, and cannot open programs or scripts from your folders.

## What it cannot protect you from
- Someone using your unlocked PC, or malware on it.
- A website that labels a button wrongly. Read the question before you confirm.
- What your AI provider does with the text it receives (see PRIVACY.md).

## If a PIN or key leaks
1. Change `ACCESS_PIN` (in `.env`, and in Vercel). In the cloud this signs out every device. On the PC also delete `data\auth_tokens.json` and restart.
2. Make new keys at Google AI Studio, Supabase and your router, and delete the old ones.
3. Remove Google access at myaccount.google.com/permissions, and WhatsApp under Linked devices on your phone.

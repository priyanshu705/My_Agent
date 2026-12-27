# Running My Agent as a service for many people

Without these steps nothing changes: the app stays the single-user version with a PIN. With `ACCOUNTS=1` people sign up with an email address, and each one has separate data, limits and PCs.

**Use a separate Supabase project and separate Vercel projects for the service.** Your own data then stays where it is.

## 1. Supabase
1. New project. In the SQL editor run the files of `cloud/migrations` in name order.
2. Authentication, Sign In / Providers, Email: on, with "Confirm email" on. Minimum password length 8.
3. Authentication, URL Configuration: Site URL and Redirect URLs = your website's address.
4. Authentication, SMTP: your own mail provider. Supabase's built-in one sends only a few emails an hour and is not meant for real users.
5. Database backups: choose a plan with daily backups or point-in-time recovery, and try a restore once.

## 2. Backend (Vercel project with root folder `cloud`)
| Variable | Meaning |
|---|---|
| `ACCOUNTS` | `1` |
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_ANON_KEY` | from Supabase, Settings, API |
| `SITE_URL` | address of the website, for example `https://app.example.com` |
| `SESSION_SECRET` | random, 32+ characters. Changing it signs everybody out |
| `DATA_KEY` | random, 32+ characters. Encrypts the Google sign-ins. **Keep a copy**: after a change everybody must connect Google again |
| `PROXY_SECRET` | random, 24+ characters, the same in the website project |
| `CRON_SECRET` | random, 16+ characters, for the daily clean-up |
| `ADMIN_EMAILS` | who sees "Administration", separated by commas |
| `GEMINI_API_KEY` or `LLM_ROUTER_URL` + `LLM_ROUTER_KEY` | the AI for everybody. Use a paid key: free ones may use the text for training and stop early |
| `DAILY_AI_CEILING` | AI steps a day for all people together (default 20000), so that a mistake cannot cost without limit |
| `PLANS_JSON` | optional, for example `{"pro": {"messages": 800, "price": "₹499 / month"}}` |
| `SIGNUPS` | `0` closes new sign-ups |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | optional, for reminders by email (port 587 or 465) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | optional. The redirect address must be `<SITE_URL>/api/google/callback` |
| `GOOGLE_GMAIL` | `0` leaves mail out, see below |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `RAZORPAY_PLAN_PRO` | optional, for the paid plan |

Do not set `ACCESS_PIN` here.

## 3. Website (Vercel project with root folder `web`)
`API_URL` = address of the backend, `PROXY_SECRET` as above, and `NEXT_PUBLIC_COMPANY`, `NEXT_PUBLIC_SUPPORT_EMAIL`, `NEXT_PUBLIC_ADDRESS` for the terms and the privacy policy.

### Reminders by email
Without this a reminder only appears while the app is open or the PC is on. Something must call the backend every minute. In Supabase switch on the extensions `pg_cron` and `pg_net`, then run once in the SQL editor, with your address and `CRON_SECRET`:
```sql
select cron.schedule('reminders', '* * * * *', $$ select net.http_post('https://app.example.com/api/cron/reminders',
  headers := '{"Authorization": "Bearer YOUR_CRON_SECRET"}'::jsonb) $$);
```

## 4. Payments
In Razorpay create a monthly plan, and a webhook to `<SITE_URL>/api/billing/webhook` with all `subscription.*` events and the secret from above. Buy one subscription yourself, see the plan change, cancel it.

## 5. Check
Put the backend's variables in a file outside this folder and run:
```
python cloud/check_saas.py path/to/settings.env
```
Then sign up yourself with two addresses, connect a PC with `connect_pc.bat`, and delete one account.

## What only you can do
- **Terms and privacy policy:** the texts are drafts. Have a lawyer check them for the countries you sell in (India: DPDP Act; EU: GDPR).
- **Google:** calendar needs Google's app verification. Reading Gmail is a "restricted" permission: Google also demands a yearly paid security assessment. Start with `GOOGLE_GMAIL=0`. Until verified, only 100 test users can connect.
- **WhatsApp, shops, IRCTC:** the PC part works in the user's own browser. These companies do not allow automation in their rules and can block accounts. Decide whether you want to offer it.
- **Windows warning:** Windows warns about downloaded programs that are not signed. A code signing certificate removes this.
- **Hosting plan:** Vercel's free plan is not for commercial use.

## Running it
- **Monitoring:** `<SITE_URL>/api/ping` says `"ready": true` only while the settings, the database and the sign-in service are fine. Point any uptime service at it, or set the repository variable `CLOUD_URL`.
- **Alarms:** lines with `DAILY_AI_CEILING` or `could not be deleted` in the Vercel log need you.
- **Support:** Administration can suspend an account or give a plan. It cannot show what people wrote.
- **A leaked secret:** `SESSION_SECRET`: replace it. `SUPABASE_SERVICE_KEY`: replace it in Supabase first, then in Vercel. `DATA_KEY`: also withdraw the app's access in the Google Cloud console.
- **Data requests:** people download and delete their own data in the app. Deletion is complete within a day; an interrupted one is finished by the daily job.
- **Limits:** a visitor has at most 8 password tries per address and 15 minutes; one account stores up to 5000 entries of each kind.

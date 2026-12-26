# What happens to your data

This describes what the software does. It is not a legal privacy policy; if you run it for other people, you need your own.

| Data | Where it is kept | Who else receives it |
|---|---|---|
| Chats, notes, tasks, reminders, facts, booking details, contacts | PC: `data\` folder. Cloud version: your Supabase database (no contacts there) | The AI provider gets what a question needs: your message, recent chat, remembered facts, and results of the tools it used |
| Mail, calendar, WhatsApp, files, screen content | Not copied. Short parts of results stay in the chat history | The AI provider, only when you ask for something that needs them |
| Voice | Not recorded by this app | The browser's speech recognition (Chrome sends audio to Google). Spoken replies go to the voice service you chose; Kokoro and the browser voice stay local |
| City for the weather | Booking details | Open-Meteo |

- **AI provider** means Google Gemini, or the services behind the router you set. On free plans they may use the text to improve their products.
- **Not encrypted on disk:** the `data\` folder, `.env`, `token.json`, and downloaded copies. Use BitLocker and a Windows password.
- **Kept until you delete it.** Chats: the newest 50 on the PC. Daily copies: 7 days. Cloud: finished PC jobs 30 days.
- **Delete:** Memory, Notes, Tasks, Reminders and Settings pages. Everything on the PC: close the agent and delete `data\`, `.env` and `token.json`. Everything in the cloud: delete the Supabase project.
- **Take it with you:** Settings, "Copy of your data".

# Updating safely

1. **Before:** Settings, "Copy of your data", Download.
2. **Cloud:** if `cloud/migrations` has a new file, run it in Supabase first. Merging to `main` deploys both Vercel projects. `20270101_accounts.sql` is only needed for the service with accounts (`docs/SAAS_SETUP.md`); the single-user version works with and without it.
3. **PC:** close the agent, `git pull` (or unpack the ZIP over the folder; `.env` and `data\` stay), start `run.bat`, then run `selftest.bat`.
4. **Check:** sign in from the phone, send "Notepad kholo", and send yourself a WhatsApp.

## Going back
- **Cloud:** in Vercel open the project, Deployments, the last good one, "Promote to Production". Migrations only add things, so older code keeps working.
- **PC:** `git checkout <last good commit>` and start `run.bat`. The page and packages are put back to that version by themselves.
- **Lost data:** Settings, "Copy of your data", Restore. Daily copies are in `data\backups`.

## Updating packages
```
uv pip compile requirements.txt requirements-dev.txt --universal --python-version 3.10 --no-annotate --no-header -o constraints.txt
uv pip compile requirements.txt requirements-extra.txt requirements-dev.txt --universal --python-version 3.11 --no-annotate --no-header -o constraints-extra.txt
```
Keep the comment lines at the top. Merge only with green CI. `cloudflared` and `windows-mcp` are pinned in `online.py` and `app/windows_mcp.py`.

## Being told when something breaks
Set the repository variable `CLOUD_URL`. The "Watch" workflow then checks the cloud app every 3 hours, and GitHub emails the owner when it fails.
On the PC, problems are in `data\agent.log`.

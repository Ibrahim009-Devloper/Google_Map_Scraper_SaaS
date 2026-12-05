# Oracle VM & Cloudflare Pages Deployment Guide (For AI Agents & Developers)

This folder explains **exact step-by-step instructions** to deploy code changes from this repository to the live **Oracle Cloud Ubuntu VM** and **Cloudflare Pages** without breaking data, `.env`, or running services.

---

## 1. Architecture Overview (Read First!)

| Component | Where it runs | URL | How it updates |
| :--- | :--- | :--- | :--- |
| **Backend API (FastAPI)** | Oracle Cloud VM (`145.241.237.146`) | `https://api.leadpluseharvesterpro.devs.li` | `scp` files to `/opt/leadpulse/` + `sudo systemctl restart leadpulse` |
| **Frontend UI** | Cloudflare Pages (auto-builds `frontend/` from GitHub `main`) | `https://leadpluseharvesterpro.devs.li` | `git push origin main` (takes ~30–60s) |
| **Fallback Frontend** | Also served by Oracle VM at `/opt/leadpulse/frontend/` | `https://api.leadpluseharvesterpro.devs.li/` | `scp` `frontend/` files to `/opt/leadpulse/frontend/` |

---

## 2. Oracle VM Connection & Credentials

- **SSH Host:** `145.241.237.146`
- **SSH User:** `ubuntu`
- **SSH Private Key (Windows):** `$env:USERPROFILE\.ssh\leadpulse_v2.key`
  *(Full path example: `C:\Users\<username>\.ssh\leadpulse_v2.key`. Never commit `.key` files to Git!)*
- **Remote App Directory:** `/opt/leadpulse`
- **Python Virtualenv:** `/opt/leadpulse/venv/bin/python3` (and `/opt/leadpulse/venv/bin/pip`)
- **Systemd Service Name:** `leadpulse.service` (`uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1`)
- **Environment File on VM:** `/opt/leadpulse/.env`
  Contains `GROQ_API_KEY`, `DEFAULT_LLM_PROVIDER`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_ANON_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `FRONTEND_ORIGINS`, `APP_URL`.
  **NEVER overwrite or delete `/opt/leadpulse/.env` or `/opt/leadpulse/data/`!**

---

## 3. Critical Rules (Prevent Common Mistakes)

1. **Windows PowerShell 5.1 syntax:**
   Locally on Windows, PowerShell 5.1 does **NOT** support `&&`. Always use `;` to chain commands locally!
   (Inside the remote `ssh ubuntu@145.241.237.146 "..."` string, Linux bash `&&` works fine.)
2. **Never delete `/opt/leadpulse/data/`:**
   `data/temp_cache.db` stores leads, search history, and `site_content`; `data/users.db` stores local user mirrors.
3. **Wait 5–6 seconds after restarting `leadpulse`:**
   Uvicorn takes ~3–4 seconds to boot. Always run `sleep 6 && systemctl is-active leadpulse` before checking `/health` (hitting `/health` too early causes a temporary `502 Bad Gateway` from Nginx).
4. **Always run tests before deploying:**
   Run `node --check frontend/js/app.js` (if JS changed) and `pytest tests/test_6_production_bugs.py -q` before uploading to the VM.
5. **Always push to GitHub `main` as well:**
   Cloudflare Pages serves the public frontend (`https://leadpluseharvesterpro.devs.li`) directly from GitHub `main`. If you only `scp` to Oracle VM without `git push origin main`, users visiting the main site will still see the old frontend!

---

## 4. Exact Step-by-Step Deployment Commands

### Option A: Use the included helper script
From the repo root in PowerShell:
```powershell
.\`push_ORACLE VM\deploy.ps1\`
```
*(Or run the manual commands below.)*

### Option B: Manual `scp` + `ssh` + `git push` (Recommended when deploying specific files)

#### Step 1: Verify locally first
```powershell
node --check frontend/js/app.js ; node --check frontend/js/admin.js ; pytest tests/test_6_production_bugs.py -q
```

#### Step 2: Upload changed files to `/opt/leadpulse/`
Upload only what you changed (or all core folders):
```powershell
scp -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" config.py proxy_manager.py ubuntu@145.241.237.146:/opt/leadpulse/
scp -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" agent/*.py ubuntu@145.241.237.146:/opt/leadpulse/agent/
scp -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" backend/*.py backend/*.sql ubuntu@145.241.237.146:/opt/leadpulse/backend/
scp -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" frontend/*.html frontend/*.js ubuntu@145.241.237.146:/opt/leadpulse/frontend/
scp -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" frontend/js/*.js ubuntu@145.241.237.146:/opt/leadpulse/frontend/js/
```

*(If you added a new Python package to `requirements.txt`, also install it in the VM venv:)*
```powershell
ssh -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" ubuntu@145.241.237.146 "/opt/leadpulse/venv/bin/pip install <package_name>"
```

#### Step 3: Restart the backend service & verify it is `active`
```powershell
ssh -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" ubuntu@145.241.237.146 "sudo systemctl restart leadpulse && sleep 6 && systemctl is-active leadpulse"
```
Expected output: `active`

If it prints `activating` or `failed`, inspect the exact traceback immediately:
```powershell
ssh -i "$env:USERPROFILE\.ssh\leadpulse_v2.key" ubuntu@145.241.237.146 "sudo journalctl -u leadpulse -n 40 --no-pager"
```

#### Step 4: Verify live `/health` endpoint
```powershell
python -c "import urllib.request; r = urllib.request.urlopen('https://api.leadpluseharvesterpro.devs.li/health', timeout=10); print(r.status, r.read().decode())"
```
Expected output:
`200 {"status":"active","service":"LeadPulse Harvester Pro","supabase_connected":true,...}`

#### Step 5: Commit & push to GitHub (`origin/main`) for Cloudflare Pages
```powershell
git status
git add <changed_files>
git commit -m "describe your change"
git push origin main
```
Wait ~30–60 seconds for Cloudflare Pages to finish deploying `frontend/` to `https://leadpluseharvesterpro.devs.li`.

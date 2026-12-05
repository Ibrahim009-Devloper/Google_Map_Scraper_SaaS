# Deploy LeadPulse Harvester Pro to Oracle VM + verify health
$ErrorActionPreference = "Stop"
$Key = "$env:USERPROFILE\.ssh\leadpulse_v2.key"
$Remote = "ubuntu@145.241.237.146"

if (-not (Test-Path $Key)) {
    Write-Error "SSH key not found at $Key"
    exit 1
}

Write-Host "[1/4] Uploading root, agent, backend, and frontend files to Oracle VM..." -ForegroundColor Cyan
scp -i $Key config.py proxy_manager.py "${Remote}:/opt/leadpulse/"
scp -i $Key agent/*.py "${Remote}:/opt/leadpulse/agent/"
scp -i $Key backend/*.py backend/*.sql "${Remote}:/opt/leadpulse/backend/"
scp -i $Key frontend/*.html frontend/*.js "${Remote}:/opt/leadpulse/frontend/"
scp -i $Key frontend/js/*.js "${Remote}:/opt/leadpulse/frontend/js/"

Write-Host "[2/4] Restarting leadpulse.service on Oracle VM..." -ForegroundColor Cyan
ssh -i $Key $Remote "sudo systemctl restart leadpulse && sleep 6 && systemctl is-active leadpulse"

Write-Host "[3/4] Checking live /health endpoint..." -ForegroundColor Cyan
python -c "import urllib.request; r = urllib.request.urlopen('https://api.leadpluseharvesterpro.devs.li/health', timeout=15); print(r.status, r.read().decode())"

Write-Host "[4/4] Done! Remember to run 'git push origin main' so Cloudflare Pages updates the frontend." -ForegroundColor Green

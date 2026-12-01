#!/usr/bin/env bash
set -euo pipefail

# Cloudflare Pages Build Command:
#   bash deploy/cloudflare-build.sh
# Cloudflare Pages Build Output Directory:
#   frontend
# Cloudflare Pages Environment Variable:
#   API_BASE_URL=http://145.241.237.146  (or https://api.yourdomain.com)

API_URL="${API_BASE_URL:-}"
API_URL="${API_URL%/}"

cat > frontend/config.js <<EOF
window.LEADPULSE_API_BASE = "${API_URL}";
EOF

echo "Configured Cloudflare frontend API base: '${API_URL}'"

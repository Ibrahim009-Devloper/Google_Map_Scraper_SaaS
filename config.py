"""
Configuration settings for Autonomous AI Google Maps Lead Generation Agent.
"""

import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Base Directories
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
PLANS_DIR = OUTPUT_DIR / "plans"
LEADS_DIR = OUTPUT_DIR / "leads"
DATA_DIR = BASE_DIR / "data"

# Ensure directories exist
PLANS_DIR.mkdir(parents=True, exist_ok=True)
LEADS_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Database & Quota Settings
TEMP_DB_PATH = DATA_DIR / "temp_cache.db"
STORE_LEADS_IN_SUPABASE = os.getenv("STORE_LEADS_IN_SUPABASE", "false").lower().strip() == "true"
ANONYMOUS_LEAD_LIMIT = int(os.getenv("ANONYMOUS_LEAD_LIMIT", "25"))
ANONYMOUS_JOB_LIMIT = int(os.getenv("ANONYMOUS_JOB_LIMIT", "1000000"))

# Outbound proxy pool (Webshare). Never log these values; proxy_manager only
# exposes host:port labels. A local proxies.txt is used when the env var is empty.
WEBSHARE_PROXIES = os.getenv("WEBSHARE_PROXIES", "").strip()
PROXY_FILE_PATH = BASE_DIR / "proxies.txt"

def clean_env_str(val: Optional[str]) -> str:
    """Strips outer quotes, whitespace, and formatting anomalies from environment variables."""
    if not val:
        return ""
    cleaned = str(val).strip().strip("\"'").strip()
    if cleaned.lower().startswith("bearer "):
        cleaned = cleaned[7:].strip()
    # If the user left dummy placeholder text from .env.example, treat as unset
    if "your_supabase_" in cleaned or "your_gemini_" in cleaned or "your_groq_" in cleaned or "your_cerebras_" in cleaned or "your_openrouter_" in cleaned:
        return ""
    return cleaned


def _parse_api_key_list(*env_names: str) -> list[str]:
    """Parses one or more env vars containing single or comma-separated API keys."""
    out: list[str] = []
    seen: set[str] = set()
    for name in env_names:
        raw = os.getenv(name, "")
        for part in str(raw).split(","):
            cleaned = clean_env_str(part)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


# LLM Configuration (supports comma-separated multi-key fallback lists)
GEMINI_API_KEYS = _parse_api_key_list("GEMINI_API_KEYS", "GEMINI_API_KEY")
GROQ_API_KEYS = _parse_api_key_list("GROQ_API_KEYS", "GROQ_API_KEY")
GEMINI_API_KEY = GEMINI_API_KEYS[0] if GEMINI_API_KEYS else ""
GROQ_API_KEY = GROQ_API_KEYS[0] if GROQ_API_KEYS else ""
DEFAULT_LLM_PROVIDER = os.getenv("DEFAULT_LLM_PROVIDER", "gemini").lower().strip()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
CEREBRAS_API_KEY = clean_env_str(os.getenv("CEREBRAS_API_KEY", ""))
CEREBRAS_MODEL = os.getenv("CEREBRAS_MODEL", "llama3.1-8b")
OPENROUTER_API_KEY = clean_env_str(os.getenv("OPENROUTER_API_KEY", ""))
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
CLOUDFLARE_API_TOKEN = clean_env_str(os.getenv("CLOUDFLARE_API_TOKEN", ""))
CLOUDFLARE_ACCOUNT_ID = clean_env_str(os.getenv("CLOUDFLARE_ACCOUNT_ID", ""))
CLOUDFLARE_MODEL = os.getenv("CLOUDFLARE_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
COHERE_API_KEY = clean_env_str(os.getenv("COHERE_API_KEY", ""))
COHERE_MODEL = os.getenv("COHERE_MODEL", "command-a-03-2025")

# Website Intelligence (Zero-Cost 3-Tier Engine)
GLICLASS_MODEL_ID = os.getenv("GLICLASS_MODEL_ID", "knowledgator/gliclass-base-v3.0")
WAPPALYZER_CLI_PATH = os.getenv(
    "WAPPALYZER_CLI_PATH",
    str(BASE_DIR / "bin" / ("wappalyzer-cli.exe" if os.name == "nt" else "wappalyzer-cli")),
)


# Supabase Configuration
SUPABASE_URL = clean_env_str(os.getenv("SUPABASE_URL", "")).rstrip("/")
SUPABASE_KEY = clean_env_str(os.getenv("SUPABASE_KEY", ""))
SUPABASE_ANON_KEY = clean_env_str(os.getenv("SUPABASE_ANON_KEY", ""))
GOOGLE_CLIENT_ID = clean_env_str(os.getenv("GOOGLE_CLIENT_ID", ""))
PRIMARY_ADMIN_EMAIL = clean_env_str(os.getenv("ADMIN_EMAIL", "ibrahim009.developer@gmail.com")).lower()

# If SUPABASE_ANON_KEY was not explicitly provided or invalid, check if SUPABASE_KEY is an anon key
if not SUPABASE_ANON_KEY and SUPABASE_KEY:
    try:
        import base64
        import json
        parts = SUPABASE_KEY.split(".")
        if len(parts) >= 2:
            padding = "=" * (4 - len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(parts[1] + padding).decode("utf-8"))
            if payload.get("role") == "anon":
                SUPABASE_ANON_KEY = SUPABASE_KEY
    except Exception:
        pass

# HTTP & Scraping Settings
DEFAULT_IMPERSONATE = "chrome124"
DEFAULT_TIMEOUT = 15
WEB_TIMEOUT = 5
MAX_ENRICHMENT_WORKERS = int(os.getenv("MAX_ENRICHMENT_WORKERS", "10"))
MAX_CONCURRENT_ENRICHMENT = MAX_ENRICHMENT_WORKERS

# Pagination Defaults
DEFAULT_MAX_PAGES_PER_SEARCH = 6
RESULTS_PER_PAGE = 20

# Social & Directory domains (businesses with only these URLs are categorized as 'Social Link Only')
SOCIAL_OR_DIRECTORY_DOMAINS = (
    "facebook.com",
    "fb.com",
    "instagram.com",
    "linkedin.com",
    "linktr.ee",
    "wa.me",
    "youtube.com",
    "tiktok.com",
    "foodpanda.",
    "twitter.com",
    "x.com",
)

"""
Platform & Tech-Stack Detector (Layer 1).
Invokes the isolated standalone Go binary `wappalyzer-cli` (wappalyzergo) via subprocess
when available to avoid any GPL contamination in Python, falling back cleanly to
`agent.web_enricher.detect_cms` + Magento/WooCommerce checks and normalizing to 'Custom'.
"""

import json
import os
import subprocess
from typing import Dict, List, Optional

from config import WAPPALYZER_CLI_PATH
from agent.web_enricher import detect_cms

_PLATFORM_PRIORITY: tuple[tuple[str, str], ...] = (
    ("woocommerce", "WooCommerce"),
    ("shopify", "Shopify"),
    ("magento", "Magento"),
    ("bigcommerce", "BigCommerce"),
    ("prestashop", "PrestaShop"),
    ("webflow", "Webflow"),
    ("squarespace", "Squarespace"),
    ("wix", "Wix"),
    ("framer", "Framer"),
    ("next.js", "Next.js"),
    ("wordpress", "WordPress"),
    ("godaddy", "GoDaddy Website Builder"),
    ("duda", "Duda"),
    ("weebly", "Weebly"),
    ("hubspot", "HubSpot"),
    ("joomla", "Joomla"),
    ("drupal", "Drupal"),
)


def _normalize_platform_name(raw_name: Optional[str]) -> str:
    if not raw_name:
        return "Custom"
    low = raw_name.strip().lower()
    for token, canonical in _PLATFORM_PRIORITY:
        if token in low:
            return canonical
    return raw_name.strip()


def _pick_from_tech_list(technologies: List[str]) -> Optional[str]:
    lowered = [str(t).strip().lower() for t in technologies if t]
    for token, canonical in _PLATFORM_PRIORITY:
        if any(token in t for t in lowered):
            return canonical
    return None


def _run_wappalyzer_cli(
    html: str,
    headers: Optional[Dict[str, str]],
    cli_path: str,
    timeout: float = 2.0,
) -> Optional[List[str]]:
    if not cli_path or not os.path.isfile(cli_path):
        return None
    header_map: Dict[str, List[str]] = {}
    for k, v in (headers or {}).items():
        if isinstance(v, list):
            header_map[str(k)] = [str(x) for x in v]
        else:
            header_map[str(k)] = [str(v)]
    payload = json.dumps({"headers": header_map, "html": (html or "")[:250000]}).encode("utf-8")
    try:
        proc = subprocess.run(
            [cli_path],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        data = json.loads(proc.stdout.decode("utf-8", errors="replace"))
        techs = data.get("technologies")
        if isinstance(techs, list):
            return [str(t) for t in techs]
    except Exception:
        return None
    return None


def detect_platform(
    html: str,
    headers: Optional[Dict[str, str]] = None,
    cli_path: Optional[str] = None,
) -> str:
    """
    Detects the primary web platform (Shopify, WooCommerce, WordPress, Wix, Squarespace,
    Webflow, Magento, Next.js, Framer, etc.) or returns 'Custom' for bespoke HTML.
    """
    if not html and not headers:
        return "unknown"

    effective_cli = cli_path if cli_path is not None else WAPPALYZER_CLI_PATH
    techs = _run_wappalyzer_cli(html or "", headers, effective_cli)
    if techs:
        chosen = _pick_from_tech_list(techs)
        if chosen:
            return chosen

    # Fast pure-Python fallback
    low = (html or "").lower()
    if "woocommerce" in low or "wc-block" in low or "wc-add-to-cart" in low:
        return "WooCommerce"
    if "x-magento-init" in low or "mage/cookies" in low or "/static/version" in low and "magento" in low:
        return "Magento"

    cms = detect_cms(html or "", headers=headers)
    if cms:
        return _normalize_platform_name(cms)

    return "Custom"

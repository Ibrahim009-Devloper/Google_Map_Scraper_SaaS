"""
Layer 2 — Local Zero-Shot Classifier using GLiClass (knowledgator/gliclass-base-v3.0).
Loads lazily ONCE inside a thread-safe singleton on CPU (~1.2–1.5 GB RAM) so 10 concurrent
scraping workers share a single model instance without duplicating RAM.
"""

import logging
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

try:
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:
    from selectolax.parser import HTMLParser

from config import GLICLASS_MODEL_ID
from agent.web_enricher import extract_domain, is_safe_public_url

logger = logging.getLogger(__name__)

_BINARY_EXT_RE = re.compile(
    r"\.(?:pdf|jpe?g|png|gif|svg|webp|ico|zip|rar|tar|gz|mp4|mp3|avi|mov|doc|docx|xls|xlsx|ppt|pptx|css|js|xml|json)$",
    re.I,
)

_HIGH_VALUE_SUBPAGE_PRIORITIES: List[Tuple[re.Pattern, int]] = [
    (re.compile(r"\b(?:shop|store|products?|catalog|catalogue)\b", re.I), 100),
    (re.compile(r"\b(?:menu|order(?:-online)?|takeaway|delivery)\b", re.I), 95),
    (re.compile(r"\b(?:services?|solutions?|what-we-do|offerings?|specialties)\b", re.I), 85),
    (re.compile(r"\b(?:pricing|plans|packages|parts|supplies)\b", re.I), 75),
]


def _default_gliclass_loader(model_id: str) -> Callable[..., Any]:
    """Loads GLiClass ZeroShotClassificationPipeline on CPU."""
    from gliclass import GLiClassModel, ZeroShotClassificationPipeline
    from transformers import AutoTokenizer

    model = GLiClassModel.from_pretrained(model_id)
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    return ZeroShotClassificationPipeline(
        model,
        tokenizer,
        classification_type="multi-label",
        device="cpu",
    )


class GLiClassRunner:
    """Thread-safe lazy singleton wrapper around GLiClass zero-shot classification."""

    def __init__(
        self,
        model_id: str = GLICLASS_MODEL_ID,
        pipeline_loader: Optional[Callable[[], Callable[..., Any]]] = None,
    ) -> None:
        self._model_id = model_id
        self._loader = pipeline_loader or (lambda: _default_gliclass_loader(self._model_id))
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._pipeline: Optional[Callable[..., Any]] = None
        self._load_attempted: bool = False
        self._load_failed: bool = False

    def _ensure_loaded(self) -> Optional[Callable[..., Any]]:
        if self._pipeline is not None:
            return self._pipeline
        if self._load_failed:
            return None
        with self._lock:
            if self._pipeline is not None:
                return self._pipeline
            if self._load_failed:
                return None
            self._load_attempted = True
            try:
                self._pipeline = self._loader()
                return self._pipeline
            except Exception as exc:
                self._load_failed = True
                logger.warning(
                    "GLiClass (%s) unavailable locally (%s); uncertain cases will escalate to Layer 3 LLM.",
                    self._model_id,
                    exc,
                )
                return None

    def score_labels(self, text: str, labels: List[str]) -> Tuple[Optional[str], float]:
        """
        Scores `text` against `labels` and returns `(best_label, best_score)` in [0.0, 1.0].
        If GLiClass is unavailable or inference fails, returns `(None, 0.50)` so the caller
        escalates honestly to Layer 3 rather than crashing or guessing.
        """
        clean_labels = [lbl.strip() for lbl in (labels or []) if lbl and lbl.strip()]
        if not text or not clean_labels:
            return None, 0.0

        pipe = self._ensure_loaded()
        if pipe is None:
            return None, 0.50

        try:
            with self._infer_lock:
                raw = pipe(text, clean_labels, threshold=0.0)
            # Normalize output: either List[Dict] or List[List[Dict]]
            candidates: List[Dict[str, Any]] = []
            if isinstance(raw, list) and raw:
                if isinstance(raw[0], list):
                    candidates = [c for c in raw[0] if isinstance(c, dict)]
                elif isinstance(raw[0], dict):
                    candidates = [c for c in raw if isinstance(c, dict)]
            if not candidates:
                return None, 0.50

            best = max(candidates, key=lambda c: float(c.get("score", 0.0)))
            best_label = str(best.get("label") or "").strip() or None
            best_score = max(0.0, min(1.0, float(best.get("score", 0.0))))
            return best_label, round(best_score, 4)
        except Exception as exc:
            logger.warning("GLiClass inference failed (%s); escalating to Layer 3.", exc)
            return None, 0.50


_SINGLETON_LOCK = threading.Lock()
_SINGLETON_RUNNER: Optional[GLiClassRunner] = None


def get_gliclass_runner() -> GLiClassRunner:
    """Returns the process-wide shared GLiClassRunner singleton."""
    global _SINGLETON_RUNNER
    if _SINGLETON_RUNNER is not None:
        return _SINGLETON_RUNNER
    with _SINGLETON_LOCK:
        if _SINGLETON_RUNNER is None:
            _SINGLETON_RUNNER = GLiClassRunner()
    return _SINGLETON_RUNNER


def discover_high_value_internal_links(
    html: str,
    base_url: str,
    max_links: int = 2,
    target_paths: Optional[List[str]] = None,
) -> List[str]:
    """
    Discovers up to `max_links` safe HTML subpages (or explicitly allowed external
    ATS/store domains listed in `target_paths`, e.g. greenhouse.io, lever.co).
    Rejects private/loopback IPs (SSRF) and binary assets (.pdf, images).
    """
    if not html or not base_url or not is_safe_public_url(base_url):
        return []

    base_domain = extract_domain(base_url)
    if not base_domain:
        return []

    parsed_base = urlparse(base_url)
    normalized_base = f"{parsed_base.scheme}://{parsed_base.netloc}{parsed_base.path.rstrip('/') or '/'}"

    norm_targets = [str(t or "").strip().lower().strip("/") for t in (target_paths or []) if str(t or "").strip()]
    allowed_ext_domains = {t for t in norm_targets if "." in t}
    path_tokens = [t for t in norm_targets if "." not in t]

    tree = HTMLParser(html)
    scored: Dict[str, int] = {}

    for node in tree.css("a[href]"):
        href = (node.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        try:
            resolved_str = urljoin(base_url, href).split("#", 1)[0]
            if not is_safe_public_url(resolved_str):
                continue
            parsed = urlparse(resolved_str)
            link_domain = extract_domain(resolved_str)
            is_same_domain = (link_domain == base_domain)
            is_allowed_ext = any(
                link_domain == ext or link_domain.endswith("." + ext)
                for ext in allowed_ext_domains
            )
            if not is_same_domain and not is_allowed_ext:
                continue

            path = parsed.path or "/"
            if _BINARY_EXT_RE.search(path):
                continue
            canonical = f"{parsed.scheme}://{parsed.netloc}{path.rstrip('/') or '/'}"
            if canonical == normalized_base:
                continue

            label = " ".join((node.text(separator=" ", strip=True) or "").split())
            haystack = f"{re.sub(r'[-_/]+', ' ', path)} {label}".lower()
            best_prio = 0

            # Planner-specified target_paths get top priority (150 for external ATS/store, 120 for path/label match)
            if is_allowed_ext:
                best_prio = 150
            elif path_tokens:
                for tok in path_tokens:
                    if tok in haystack:
                        best_prio = max(best_prio, 120)

            if best_prio == 0 and is_same_domain:
                for pat, prio in _HIGH_VALUE_SUBPAGE_PRIORITIES:
                    if pat.search(haystack) and prio > best_prio:
                        best_prio = prio

            if best_prio > 0 and best_prio > scored.get(canonical, 0):
                scored[canonical] = best_prio
        except Exception:
            continue

    ranked = sorted(scored.items(), key=lambda kv: kv[1], reverse=True)
    return [url for url, _ in ranked[:max_links]]

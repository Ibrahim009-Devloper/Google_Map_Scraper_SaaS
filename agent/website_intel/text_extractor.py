"""
Hybrid Clean Text Extractor (Layer 1 — selectolax + trafilatura >= 1.8.0 Apache-2.0).
Combines high-signal metadata/headings/nav CTAs with main body text, truncated cleanly
to a 150–200 word budget for Layer-2 GLiClass and Layer-3 batched LLM classification.
"""

import re
from typing import List

try:
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:
    from selectolax.parser import HTMLParser
import trafilatura


def _clean_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def extract_hybrid_clean_text(html: str, max_words: int = 180) -> str:
    """
    Produces a compact 150-200 word representation combining:
    - selectolax: <title>, <meta name='description'>, <h1>/<h2>, nav/CTA button text
    - trafilatura (Apache-2.0 >= 1.8.0): main body text
    """
    if not html:
        return ""

    tree = HTMLParser(html)
    parts: List[str] = []
    seen_lower: set[str] = set()

    def _push(chunk: str) -> None:
        cleaned = _clean_line(chunk)
        if not cleaned:
            return
        low = cleaned.lower()
        if low in seen_lower:
            return
        seen_lower.add(low)
        parts.append(cleaned)

    title_node = tree.css_first("title")
    if title_node:
        _push(title_node.text(strip=True))

    meta_desc = tree.css_first('meta[name="description"], meta[property="og:description"]')
    if meta_desc:
        _push(meta_desc.attributes.get("content") or "")

    for heading in tree.css("h1, h2")[:4]:
        _push(heading.text(separator=" ", strip=True))

    nav_labels: List[str] = []
    for node in tree.css("nav a, header a, button")[:12]:
        txt = _clean_line(node.text(separator=" ", strip=True))
        if 2 <= len(txt) <= 35 and txt.lower() not in {x.lower() for x in nav_labels}:
            nav_labels.append(txt)
        if len(nav_labels) >= 8:
            break
    if nav_labels:
        _push(" | ".join(nav_labels))

    body_text = ""
    try:
        extracted = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=False,
            no_fallback=False,
        )
        if extracted:
            body_text = _clean_line(extracted)
    except Exception:
        body_text = ""

    if not body_text and tree.body is not None:
        # Remove script/style/noscript tags from fallback body text
        for bad in tree.css("script, style, noscript, svg"):
            bad.decompose()
        body_text = _clean_line(tree.body.text(separator=" ", strip=True))

    if body_text:
        _push(body_text)

    combined = " ".join(parts)
    words = combined.split()
    if len(words) > max_words:
        return " ".join(words[:max_words])
    return combined

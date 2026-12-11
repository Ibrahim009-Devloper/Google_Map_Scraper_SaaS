"""
Master Website Intelligence Engine (Orchestrates 30-Day Cache -> Layer 1 -> Layer 2 -> Layer 3).
"""

import datetime
import re
from typing import Any, Callable, Dict, List, Literal, Optional
from urllib.parse import urlparse

from agent.schemas import LeadItem, WebsiteIntelligencePlan
from agent.website_intel.batch_queue import Layer3BatchQueue, Layer3PendingJobItem
from agent.website_intel.domain_cache import (
    compute_query_hash,
    get_cached_domain_layer1,
    get_cached_verdict,
    normalize_cache_domain,
    set_cached_domain_layer1,
    set_cached_verdict,
)
from agent.website_intel.gliclass_runner import (
    GLiClassRunner,
    discover_high_value_internal_links,
    get_gliclass_runner,
)
from agent.website_intel.platform_detector import detect_platform
from agent.website_intel.schemas import WebsiteIntelResult
from agent.website_intel.signals import evaluate_required_signals, extract_universal_signals
from agent.website_intel.text_extractor import extract_hybrid_clean_text
from agent.website_intel.deep_probe import (
    extract_targeted_snippets,
    probe_ats_jobs,
    probe_product_catalog,
)

EvalOutcome = Literal["matched", "bonus", "discarded", "queued_layer3"]


_GENERIC_SCHEMA_TYPES = frozenset({
    "WebSite", "WebPage", "BreadcrumbList", "ImageObject", "SearchAction",
    "Organization", "LocalBusiness", "CollectionPage", "ItemList",
})


def _derive_website_type(
    platform: str,
    signals: Dict[str, Any],
    intel_plan: WebsiteIntelligencePlan,
) -> str:
    schema_types = [
        str(s) for s in (signals.get("schema_types") or [])
        if str(s) not in _GENERIC_SCHEMA_TYPES
    ]
    if schema_types:
        base_type = schema_types[0]
    elif intel_plan.niche_labels:
        base_type = intel_plan.niche_labels[0]
    elif signals.get("has_delivery_partner") or signals.get("has_online_order"):
        base_type = "Online Ordering / Delivery"
    elif signals.get("has_cart") or signals.get("has_checkout"):
        base_type = f"E-commerce ({platform})" if platform and platform != "Custom" else "E-commerce Store"
    elif signals.get("has_booking"):
        base_type = "Online Booking Business"
    elif signals.get("has_pricing_page") and signals.get("has_live_chat"):
        base_type = "SaaS / Tech Service"
    elif intel_plan.raw_condition:
        base_type = intel_plan.raw_condition[:60]
    else:
        base_type = platform if platform and platform != "Custom" else "Business Website"

    if intel_plan.signals_required.get("has_booking") is False and "no booking" not in base_type.lower():
        if "ordering" in base_type.lower() or "delivery" in base_type.lower() or base_type in ("Restaurant", "FastFoodRestaurant", "FoodEstablishment"):
            return f"{base_type} (No Booking)"
    return base_type


def _append_negative_signal_evidence(
    evidence: List[str],
    signals_required: Dict[str, bool],
) -> List[str]:
    out = list(evidence or [])
    for sig_key, expected in (signals_required or {}).items():
        if expected is False:
            short_name = sig_key[4:] if sig_key.startswith("has_") else sig_key
            tag = f"no_{short_name}: none detected"
            if tag not in out and len(out) < 10:
                out.append(tag)
    return out


def _compute_signal_confidence(
    signals: Dict[str, Any],
    evidence: List[str],
    platform: str,
) -> float:
    score = 0.78
    if signals.get("has_delivery_partner"):
        score += 0.06
    if signals.get("has_cart") or signals.get("has_checkout"):
        score += 0.05
    if signals.get("has_online_order"):
        score += 0.03
    if platform and platform not in ("Custom", "unknown"):
        score += 0.02
    if signals.get("has_schema_org"):
        score += 0.02
    if len(evidence) >= 3:
        score += 0.02
    return round(min(0.98, score), 2)


class WebsiteIntelEngine:
    """Executes the 3-tier Website Intelligence pipeline on a single lead's homepage HTML."""

    def __init__(
        self,
        gliclass_runner: Optional[GLiClassRunner] = None,
        batch_queue: Optional[Layer3BatchQueue] = None,
        cache_ttl_days: int = 30,
    ) -> None:
        self._gliclass = gliclass_runner
        self._batch_queue = batch_queue
        self._cache_ttl_days = cache_ttl_days

    def _get_gliclass(self) -> GLiClassRunner:
        return self._gliclass if self._gliclass is not None else get_gliclass_runner()

    def evaluate_lead(
        self,
        lead: LeadItem,
        html: Optional[str],
        headers: Optional[Dict[str, str]],
        intel_plan: WebsiteIntelligencePlan,
        subpage_fetcher: Optional[Callable[[str], Optional[str]]] = None,
    ) -> EvalOutcome:
        """
        Evaluates a single lead against `intel_plan`, populates `lead.website_intel`,
        and returns one of: 'matched', 'bonus', 'discarded', or 'queued_layer3'.
        """
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        url = lead.website_url or ""
        domain = normalize_cache_domain(url)

        # Unreachable / blocked website -> discard so only valid, verifiable leads are returned
        if html is None:
            unknown_res = WebsiteIntelResult(
                status="unknown",
                website_type="unknown",
                website_type_confidence=0.0,
                platform="unknown",
                signals={},
                evidence=["website unreachable or blocked"],
                website_intel_checked_at=now_iso,
                is_bonus=False,
            )
            lead.website_intel = unknown_res.to_lead_dict()
            return "discarded"

        query_hash = compute_query_hash(intel_plan)

        # 0. Query-specific 30-day verdict cache
        cached_verdict = get_cached_verdict(domain, query_hash, ttl_days=self._cache_ttl_days)
        if cached_verdict is not None:
            lead.website_intel = cached_verdict.to_lead_dict()
            if cached_verdict.platform and cached_verdict.platform not in ("Custom", "unknown") and not lead.cms_tech:
                lead.cms_tech = cached_verdict.platform
            if cached_verdict.status == "matched":
                return "matched"
            if cached_verdict.status in ("no_match", "unknown"):
                return "discarded"
            return "bonus"

        # 1. Layer-1 30-day domain cache (platform, universal signals, evidence, clean text)
        needs_text = bool(intel_plan.niche_labels or intel_plan.is_complex_logic)
        cached_l1 = get_cached_domain_layer1(domain, ttl_days=self._cache_ttl_days)
        if cached_l1 is not None:
            platform = cached_l1["platform"]
            signals = cached_l1["signals"]
            evidence = list(cached_l1["evidence"])
            clean_text = cached_l1["clean_text"]
            checked_at = cached_l1["checked_at"]
            if needs_text and not clean_text and html:
                clean_text = extract_hybrid_clean_text(html, max_words=180)
                set_cached_domain_layer1(domain, platform, signals, evidence, clean_text, checked_at=checked_at)
        else:
            platform = detect_platform(html, headers=headers)
            signals, evidence = extract_universal_signals(html, url=url)
            clean_text = extract_hybrid_clean_text(html, max_words=180) if needs_text else ""
            checked_at = now_iso
            set_cached_domain_layer1(domain, platform, signals, evidence, clean_text, checked_at=checked_at)

        if platform and platform not in ("Custom", "unknown") and not lead.cms_tech:
            lead.cms_tech = platform

        # 1b. Hard-reject deterministic NEGATIVE signal violations (e.g. has_booking=False when booking_cta is present)
        # even if is_complex_logic=True, so LLM can never override concrete disqualifying evidence.
        neg_sigs = {k: False for k, v in (intel_plan.signals_required or {}).items() if v is False}
        if neg_sigs and not evaluate_required_signals(signals, neg_sigs):
            no_match_res = WebsiteIntelResult(
                status="no_match",
                website_type=_derive_website_type(platform, signals, intel_plan),
                website_type_confidence=0.95,
                platform=platform,
                signals=signals,
                evidence=evidence,
                website_intel_checked_at=checked_at,
                is_bonus=False,
            )
            lead.website_intel = no_match_res.to_lead_dict()
            set_cached_verdict(domain, query_hash, no_match_res)
            return "discarded"

        # 2. Complex logic routes directly to Layer-3 LLM batching with signals + clean_text
        if intel_plan.is_complex_logic:
            if self._batch_queue is not None:
                self._batch_queue.enqueue(
                    Layer3PendingJobItem(
                        lead=lead,
                        domain=domain,
                        query_hash=query_hash,
                        platform=platform,
                        signals=signals,
                        evidence=evidence,
                        clean_text=clean_text,
                        intel_plan=intel_plan,
                    )
                )
                return "queued_layer3"
            uncertain_res = WebsiteIntelResult(
                status="uncertain",
                website_type="uncertain",
                website_type_confidence=0.50,
                platform=platform,
                signals=signals,
                evidence=evidence,
                website_intel_checked_at=checked_at,
                is_bonus=True,
            )
            lead.website_intel = uncertain_res.to_lead_dict()
            return "bonus"

        # 3. Layer-1 Fast Gate on required signals
        if intel_plan.signals_required and not evaluate_required_signals(signals, intel_plan.signals_required):
            no_match_res = WebsiteIntelResult(
                status="no_match",
                website_type=_derive_website_type(platform, signals, intel_plan),
                website_type_confidence=0.95,
                platform=platform,
                signals=signals,
                evidence=evidence,
                website_intel_checked_at=checked_at,
                is_bonus=False,
            )
            lead.website_intel = no_match_res.to_lead_dict()
            set_cached_verdict(domain, query_hash, no_match_res)
            return "discarded"

        # 4. Fast Exit: purely signal-based prompt (0 AI calls!)
        if not intel_plan.niche_labels:
            final_evidence = _append_negative_signal_evidence(evidence, intel_plan.signals_required)
            conf = _compute_signal_confidence(signals, final_evidence, platform)
            matched_res = WebsiteIntelResult(
                status="matched",
                website_type=_derive_website_type(platform, signals, intel_plan),
                website_type_confidence=conf,
                platform=platform,
                signals=signals,
                evidence=final_evidence,
                website_intel_checked_at=checked_at,
                is_bonus=False,
            )
            lead.website_intel = matched_res.to_lead_dict()
            set_cached_verdict(domain, query_hash, matched_res)
            return "matched"

        # 5. Layer 2: Local GLiClass classification (~80% of niche queries)
        # If homepage yielded empty text (e.g. JS-only SPA), try 1-2 internal links before deciding;
        # never falsely discard an empty SPA as 'no_match'.
        if not (clean_text or "").strip():
            if subpage_fetcher is not None and html and url:
                extra_links = discover_high_value_internal_links(html, url, max_links=2)
                extra_chunks: List[str] = []
                for link in extra_links:
                    try:
                        sub_html = subpage_fetcher(link)
                        if sub_html:
                            sub_txt = extract_hybrid_clean_text(sub_html, max_words=100)
                            if sub_txt:
                                extra_chunks.append(sub_txt)
                    except Exception:
                        continue
                if extra_chunks:
                    clean_text = " ".join(extra_chunks)[:1400]
            if not (clean_text or "").strip():
                uncertain_res = WebsiteIntelResult(
                    status="uncertain",
                    website_type="uncertain",
                    website_type_confidence=0.0,
                    platform=platform,
                    signals=signals,
                    evidence=(evidence + ["empty rendered HTML text (JS/SPA)"])[:10],
                    website_intel_checked_at=checked_at,
                    is_bonus=True,
                )
                lead.website_intel = uncertain_res.to_lead_dict()
                return "bonus"

        def _literal_niche_match(text_blob: str, labels: List[str]) -> Optional[str]:
            if not text_blob or not labels:
                return None
            low_blob = text_blob.lower()
            for lbl in labels:
                tokens = [
                    t.rstrip("s") if len(t) > 4 and t.endswith("s") else t
                    for t in re.findall(r"[a-z0-9\u0980-\u09ff]{3,}", lbl.lower())
                    if t not in {"online", "website", "store", "shop", "with", "and", "the", "for"}
                ]
                if tokens and all(re.search(rf"\b{re.escape(tok)}", low_blob) for tok in tokens):
                    return lbl
            return None

        runner = self._get_gliclass()
        extra_evidence: List[str] = list(evidence)
        has_semantic_trap = bool((intel_plan.reject_if or "").strip())
        target_paths = list(intel_plan.target_paths or [])
        fetched_target_urls: List[str] = []
        targeted_snippets_all: List[str] = []
        is_hiring_query = bool(
            (intel_plan.signals_required or {}).get("has_careers") is True
            or any(p in ("careers", "jobs", "hiring", "greenhouse.io", "lever.co") for p in target_paths)
        )

        # Always scan FULL homepage HTML for targeted keyword snippets beyond the first 180 words
        if html and intel_plan.niche_labels:
            home_snips = extract_targeted_snippets(html, intel_plan.niche_labels, max_snippets=3)
            if home_snips:
                targeted_snippets_all.extend(home_snips)

        # When Planner specifies target_paths (e.g. /careers, greenhouse.io, /shop, /products),
        # proactively fetch up to 3 best target pages (plus ATS JSON API / deeper hops)
        # and extract FULL-PAGE targeted snippets so job titles or products further down are never truncated.
        if target_paths and subpage_fetcher is not None and html and url:
            target_links = discover_high_value_internal_links(
                html, url, max_links=3, target_paths=target_paths
            )
            if is_hiring_query and not target_links:
                parsed_u = urlparse(url)
                origin_u = f"{parsed_u.scheme}://{parsed_u.netloc}"
                target_links = [f"{origin_u}/careers", f"{origin_u}/jobs"]

            target_chunks: List[str] = []
            visited_targets: set[str] = set()
            hop_candidates: List[str] = []
            ats_probed = False

            if is_hiring_query:
                ats_url, ats_roles = probe_ats_jobs(html, url, intel_plan.niche_labels, subpage_fetcher)
                if ats_roles:
                    ats_probed = True
                    fetched_target_urls.insert(0, ats_url or url)
                    targeted_snippets_all = ats_roles[:6] + targeted_snippets_all
                    target_chunks.insert(0, f"Page({ats_url or url}): " + "; ".join(ats_roles[:8]))

            for link in target_links:
                visited_targets.add(link)
                try:
                    sub_html = subpage_fetcher(link)
                    if sub_html:
                        if is_hiring_query and not ats_probed:
                            ats_url, ats_roles = probe_ats_jobs(sub_html, link, intel_plan.niche_labels, subpage_fetcher)
                            if ats_roles:
                                ats_probed = True
                                fetched_target_urls.insert(0, ats_url or link)
                                targeted_snippets_all = ats_roles[:6] + targeted_snippets_all
                                target_chunks.insert(0, f"Page({ats_url or link}): " + "; ".join(ats_roles[:8]))

                        sub_snips = extract_targeted_snippets(sub_html, intel_plan.niche_labels, max_snippets=4)
                        sub_txt = extract_hybrid_clean_text(sub_html, max_words=150)
                        if sub_snips:
                            fetched_target_urls.insert(0, link)
                            targeted_snippets_all.extend(sub_snips)
                            target_chunks.insert(0, f"Page({link}): " + " | ".join(sub_snips[:4]))
                        elif sub_txt:
                            fetched_target_urls.append(link)
                            target_chunks.append(f"Page({link}): {sub_txt}")

                        if len(hop_candidates) < 2:
                            deeper = discover_high_value_internal_links(
                                sub_html, link, max_links=2, target_paths=target_paths
                            )
                            for d_link in deeper:
                                if d_link not in visited_targets and d_link not in hop_candidates:
                                    hop_candidates.append(d_link)
                except Exception:
                    continue

            for hop_url in hop_candidates[:2]:
                if ats_probed and targeted_snippets_all:
                    break
                try:
                    hop_html = subpage_fetcher(hop_url)
                    if hop_html:
                        if is_hiring_query and not ats_probed:
                            ats_url, ats_roles = probe_ats_jobs(hop_html, hop_url, intel_plan.niche_labels, subpage_fetcher)
                            if ats_roles:
                                ats_probed = True
                                fetched_target_urls.insert(0, ats_url or hop_url)
                                targeted_snippets_all = ats_roles[:6] + targeted_snippets_all
                                target_chunks.insert(0, f"Page({ats_url or hop_url}): " + "; ".join(ats_roles[:8]))
                                break
                        hop_snips = extract_targeted_snippets(hop_html, intel_plan.niche_labels, max_snippets=4)
                        hop_txt = extract_hybrid_clean_text(hop_html, max_words=140)
                        if hop_snips:
                            fetched_target_urls.insert(0, hop_url)
                            targeted_snippets_all.extend(hop_snips)
                            target_chunks.insert(0, f"Page({hop_url}): " + " | ".join(hop_snips[:4]))
                        elif hop_txt:
                            fetched_target_urls.append(hop_url)
                            target_chunks.append(f"Page({hop_url}): {hop_txt}")
                except Exception:
                    pass

            if target_chunks:
                home_short = " ".join((clean_text or "").split()[:45])
                focused = " | ".join(target_chunks[:3] + ([f"Home: {home_short}"] if home_short else []))
                focused_words = focused.split()
                clean_text = " ".join(focused_words[:220])
            elif targeted_snippets_all:
                clean_text = f"Page({url}): " + " | ".join(targeted_snippets_all[:4]) + " | " + clean_text

        # Deep Product Catalog Probe (T11 & deep e-commerce products):
        kw_hit = _literal_niche_match(clean_text, intel_plan.niche_labels)
        if not is_hiring_query and not kw_hit and subpage_fetcher is not None and url and intel_plan.niche_labels:
            prod_url, prod_hits = probe_product_catalog(url, platform, intel_plan.niche_labels, subpage_fetcher)
            if prod_hits:
                fetched_target_urls.insert(0, prod_url or url)
                targeted_snippets_all = prod_hits[:5] + targeted_snippets_all
                clean_text = f"Page({prod_url or url}): " + " | ".join(prod_hits[:5]) + " | " + (clean_text or "")[:400]
                kw_hit = _literal_niche_match(clean_text, intel_plan.niche_labels)

        best_label, best_score = runner.score_labels(clean_text, intel_plan.niche_labels)

        # Fallback subpage check if target_paths wasn't set and homepage was weak
        if not fetched_target_urls and best_score < 0.70 and not kw_hit and subpage_fetcher is not None and html and url:
            extra_links = discover_high_value_internal_links(html, url, max_links=2)
            extra_chunks: List[str] = []
            for link in extra_links:
                try:
                    sub_html = subpage_fetcher(link)
                    if sub_html:
                        sub_snips = extract_targeted_snippets(sub_html, intel_plan.niche_labels, max_snippets=3)
                        sub_txt = extract_hybrid_clean_text(sub_html, max_words=120)
                        if sub_snips:
                            fetched_target_urls.insert(0, link)
                            targeted_snippets_all.extend(sub_snips)
                            extra_chunks.insert(0, f"Page({link}): " + " | ".join(sub_snips[:3]))
                        elif sub_txt:
                            fetched_target_urls.append(link)
                            extra_chunks.append(f"Page({link}): {sub_txt}")
                except Exception:
                    continue
            if extra_chunks:
                home_short = " ".join((clean_text or "").split()[:60])
                enriched_words = " | ".join(extra_chunks + ([f"Home: {home_short}"] if home_short else [])).split()
                clean_text = " ".join(enriched_words[:200])
                best_label, best_score = runner.score_labels(clean_text, intel_plan.niche_labels)
                kw_hit = _literal_niche_match(clean_text, intel_plan.niche_labels)

        if fetched_target_urls:
            extra_evidence.append(f"checked_url: {fetched_target_urls[0]}")

        # Layer-2 GLiClass 0-token negative gate: clearly irrelevant sites discarded immediately (0 LLM tokens!)
        if best_score < 0.25 and not kw_hit:
            no_match_res = WebsiteIntelResult(
                status="no_match",
                website_type=best_label or "no_match",
                website_type_confidence=best_score,
                platform=platform,
                signals=signals,
                evidence=extra_evidence,
                website_intel_checked_at=checked_at,
                is_bonus=False,
            )
            lead.website_intel = no_match_res.to_lead_dict()
            set_cached_verdict(domain, query_hash, no_match_res)
            return "discarded"

        # If NO semantic false-positive trap (reject_if == ""), allow fast 0-token local match
        # ONLY when backed by a real verbatim quote from the page (never bare prompt parroting!)
        if not has_semantic_trap and kw_hit and targeted_snippets_all:
            best_label = kw_hit
            best_score = max(best_score, 0.80)
            raw_snip = targeted_snippets_all[0].strip()
            quote_snip = raw_snip if len(raw_snip) <= 140 else raw_snip[:140].rsplit(" ", 1)[0].rstrip(".,;:")
            proof_url = fetched_target_urls[0] if fetched_target_urls else url
            matched_res = WebsiteIntelResult(
                status="matched",
                website_type=best_label or intel_plan.niche_labels[0],
                website_type_confidence=best_score,
                platform=platform,
                signals=signals,
                evidence=(extra_evidence + [f"quote({proof_url}): \"{quote_snip}\""])[:10],
                website_intel_checked_at=checked_at,
                is_bonus=False,
            )
            lead.website_intel = matched_res.to_lead_dict()
            set_cached_verdict(domain, query_hash, matched_res)
            return "matched"

        # Layer 3: Nuanced / trap-prone condition (reject_if set) OR uncertain GLiClass (0.25-0.77)
        # -> send compact ~120-word snippet to batched 10-key Free LLM Verifier
        if self._batch_queue is not None:
            self._batch_queue.enqueue(
                Layer3PendingJobItem(
                    lead=lead,
                    domain=domain,
                    query_hash=query_hash,
                    platform=platform,
                    signals=signals,
                    evidence=extra_evidence,
                    clean_text=clean_text,
                    intel_plan=intel_plan,
                )
            )
            return "queued_layer3"

        uncertain_res = WebsiteIntelResult(
            status="uncertain",
            website_type="uncertain",
            website_type_confidence=best_score,
            platform=platform,
            signals=signals,
            evidence=extra_evidence,
            website_intel_checked_at=checked_at,
            is_bonus=True,
        )
        lead.website_intel = uncertain_res.to_lead_dict()
        set_cached_verdict(domain, query_hash, uncertain_res)
        return "bonus"

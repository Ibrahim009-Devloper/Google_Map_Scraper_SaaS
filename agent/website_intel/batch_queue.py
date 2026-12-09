"""
Non-Blocking Layer-3 Batch Queue.
Scraping workers enqueue uncertain or complex-logic sites without blocking; a lightweight
background worker groups 8-10 sites (or flushes after 3s idle / on drain()), invokes
FreeLLMRouter, caches verdicts, and delivers finalized leads via `on_resolved`.
"""

from dataclasses import dataclass
import datetime
import logging
import queue
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from agent.schemas import LeadItem, WebsiteIntelligencePlan
from agent.website_intel.domain_cache import set_cached_verdict
from agent.website_intel.llm_router import BatchSiteInput, FreeLLMRouter
from agent.website_intel.schemas import WebsiteIntelResult

logger = logging.getLogger(__name__)

_FLUSH_SENTINEL = object()
_STOP_SENTINEL = object()


@dataclass
class Layer3PendingJobItem:
    lead: LeadItem
    domain: str
    query_hash: str
    platform: str
    signals: Dict[str, Any]
    evidence: List[str]
    clean_text: str
    intel_plan: WebsiteIntelligencePlan


class Layer3BatchQueue:
    """Thread-safe non-blocking batcher feeding FreeLLMRouter with explicit drain() barrier."""

    def __init__(
        self,
        router: FreeLLMRouter,
        on_resolved: Callable[[LeadItem, WebsiteIntelResult], None],
        batch_size: int = 8,
        idle_flush_sec: float = 3.0,
    ) -> None:
        self._router = router
        self._on_resolved = on_resolved
        self._batch_size = max(1, min(10, int(batch_size)))
        self._idle_flush_sec = max(0.2, float(idle_flush_sec))
        self._queue: queue.Queue = queue.Queue()
        self._in_flight_lock = threading.Lock()
        self._in_flight_count = 0
        self._idle_event = threading.Event()
        self._idle_event.set()
        self._closed = False
        self._worker = threading.Thread(
            target=self._run_loop,
            name="website-intel-l3-batcher",
            daemon=True,
        )
        self._worker.start()

    def enqueue(self, item: Layer3PendingJobItem) -> None:
        if self._closed:
            return
        with self._in_flight_lock:
            self._in_flight_count += 1
            self._idle_event.clear()
        self._queue.put(item)

    def _finish_items(self, count: int) -> None:
        with self._in_flight_lock:
            self._in_flight_count = max(0, self._in_flight_count - count)
            if self._in_flight_count == 0:
                self._idle_event.set()

    def _process_batch(self, batch: List[Layer3PendingJobItem]) -> None:
        if not batch:
            return
        try:
            intel_plan = batch[0].intel_plan
            inputs = [
                BatchSiteInput(
                    site_id=str(idx),
                    domain=it.domain,
                    platform=it.platform,
                    signals=it.signals,
                    clean_text=it.clean_text,
                )
                for idx, it in enumerate(batch)
            ]
            verdicts = self._router.classify_batch_sync(inputs, intel_plan)
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

            for idx, it in enumerate(batch):
                v = verdicts.get(str(idx))
                status = v.status if v else "uncertain"
                wtype = v.website_type if v else "uncertain"
                conf = v.confidence if v else 0.50
                is_transient = bool(v.is_transient_fallback) if v else True
                ev_list = list(it.evidence or [])
                if v and v.evidence:
                    ev_list.append(f"llm: {v.evidence}")

                result = WebsiteIntelResult(
                    status=status,
                    website_type=wtype if status != "uncertain" else "uncertain",
                    website_type_confidence=conf,
                    platform=it.platform or "Custom",
                    signals=it.signals,
                    evidence=ev_list[:10],
                    website_intel_checked_at=now_iso,
                    is_bonus=(status == "uncertain"),
                )
                if not is_transient:
                    set_cached_verdict(it.domain, it.query_hash, result)
                it.lead.website_intel = result.to_lead_dict()
                if not self._closed:
                    try:
                        self._on_resolved(it.lead, result)
                    except Exception as cb_err:
                        logger.warning("Layer3BatchQueue on_resolved callback error: %s", cb_err)
        except Exception as exc:
            logger.warning("Layer3BatchQueue batch processing failed: %s", exc)
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            for it in batch:
                if self._closed:
                    break
                fallback_res = WebsiteIntelResult(
                    status="uncertain",
                    website_type="uncertain",
                    website_type_confidence=0.50,
                    platform=it.platform or "Custom",
                    signals=it.signals,
                    evidence=list(it.evidence or [])[:10],
                    website_intel_checked_at=now_iso,
                    is_bonus=True,
                )
                it.lead.website_intel = fallback_res.to_lead_dict()
                try:
                    self._on_resolved(it.lead, fallback_res)
                except Exception:
                    pass
        finally:
            self._finish_items(len(batch))

    def _run_loop(self) -> None:
        buffer: List[Layer3PendingJobItem] = []
        last_item_time = time.monotonic()

        while True:
            timeout = self._idle_flush_sec if buffer else 0.5
            try:
                msg = self._queue.get(timeout=timeout)
            except queue.Empty:
                if buffer and (time.monotonic() - last_item_time >= self._idle_flush_sec):
                    self._process_batch(buffer)
                    buffer = []
                continue

            if msg is _STOP_SENTINEL:
                if buffer:
                    self._process_batch(buffer)
                    buffer = []
                break

            if msg is _FLUSH_SENTINEL:
                if buffer:
                    self._process_batch(buffer)
                    buffer = []
                continue

            buffer.append(msg)
            last_item_time = time.monotonic()
            if len(buffer) >= self._batch_size:
                self._process_batch(buffer)
                buffer = []

    def drain(self, timeout: float = 25.0) -> None:
        """Flushes buffered items immediately and waits until all queued batches resolve."""
        if self._closed:
            return
        self._queue.put(_FLUSH_SENTINEL)
        self._idle_event.wait(timeout=timeout)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(_STOP_SENTINEL)
        self._worker.join(timeout=5.0)

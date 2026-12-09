import time
import httpx
from agent.schemas import LeadItem, WebsiteIntelligencePlan
from agent.website_intel.llm_router import BatchSiteInput, FreeLLMRouter
from agent.website_intel.batch_queue import Layer3BatchQueue, Layer3PendingJobItem


def test_router_429_cooldown_failover_and_partial_json_recovery():
    # Review Focus #4: 429 triggers 60s cooldown + failover; missing/weak items become 'uncertain'
    calls = []

    def fake_transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "generativelanguage.googleapis.com" in url:
            calls.append("gemini")
            return httpx.Response(429, json={"error": "rate limit"})
        calls.append("groq")
        content = """```json
        [
          {"id": "s1", "match": true, "website_type": "Indian Restaurant with Delivery", "confidence": 0.91, "evidence": "Deliveroo link"},
          {"id": "s2", "match": true, "website_type": "Guess", "confidence": "0.52", "evidence": "weak"},
          {"id": "s3", "match": false, "website_type": "Fine Dining Booking Only", "confidence": 0.88, "evidence": "OpenTable"}
        ]
        ```"""
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    router = FreeLLMRouter(
        providers=[
            {"name": "gemini", "api_key": "k1", "model": "gemini-2.5-flash"},
            {"name": "groq", "api_key": "k2", "model": "llama-3.3-70b-versatile"},
        ],
        transport=httpx.MockTransport(fake_transport),
    )
    plan = WebsiteIntelligencePlan(enabled=True, raw_condition="delivery without booking")
    inputs = [
        BatchSiteInput("s1", "a.com", "Custom", {}, "text 1"),
        BatchSiteInput("s2", "b.com", "Custom", {}, "text 2"),
        BatchSiteInput("s3", "c.com", "Custom", {}, "text 3"),
        BatchSiteInput("s4", "d.com", "Custom", {}, "omitted by LLM"),
    ]
    verdicts = router.classify_batch_sync(inputs, plan)
    assert calls == ["gemini", "groq"]
    assert verdicts["s1"].status == "matched"
    assert verdicts["s2"].status == "uncertain"  # < 0.70 confidence honesty rule
    assert verdicts["s3"].status == "no_match"
    assert verdicts["s4"].status == "uncertain"  # missing item safely recovered

    # Second batch within 60s must skip cooled-down gemini immediately
    calls.clear()
    router.classify_batch_sync(inputs[:1], plan)
    assert calls == ["groq"]


def test_non_blocking_batch_queue_flushes_at_batch_size_and_drains():
    batch_sizes = []

    class StubRouter:
        def classify_batch_sync(self, items, intel_plan):
            batch_sizes.append(len(items))
            time.sleep(0.05)
            from agent.website_intel.llm_router import BatchSiteVerdict
            return {
                it.site_id: BatchSiteVerdict(it.site_id, "matched", "Plumbing Parts", 0.85, "brass")
                for it in items
            }

    resolved = []
    q = Layer3BatchQueue(
        router=StubRouter(),
        on_resolved=lambda lead, res: resolved.append((lead.place_id, res.status)),
        batch_size=8,
        idle_flush_sec=3.0,
    )
    plan = WebsiteIntelligencePlan(enabled=True, raw_condition="brass fittings")
    t0 = time.perf_counter()
    for i in range(10):
        lead = LeadItem(place_id=f"p{i}", name=f"Shop {i}", website_status="Has Own Website", website_url=f"https://s{i}.com")
        q.enqueue(Layer3PendingJobItem(lead, f"s{i}.com", "qh", "Shopify", {}, [], "brass valves", plan))
    enqueue_ms = (time.perf_counter() - t0) * 1000
    assert enqueue_ms < 40.0  # workers never block on LLM latency

    q.drain(timeout=5.0)
    q.close()
    assert len(resolved) == 10
    assert 8 in batch_sizes

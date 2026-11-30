"""Dry-run checks for Webshare proxy parsing and 429 rotation (no real network)."""

from types import SimpleNamespace

from proxy_manager import ProxyManager, parse_proxy, redact_proxy_text
from agent import gmaps_client


class _NeverStop:
    def is_set(self):
        return False

    def wait(self, timeout=None):
        return False


def test_parse_webshare_ip_port_user_password_format():
    endpoint = parse_proxy("203.0.113.10:6014:webshare_user:webshare_pass")
    assert endpoint is not None
    assert endpoint.url == "http://webshare_user:webshare_pass@203.0.113.10:6014"
    assert endpoint.label == "203.0.113.10:6014"
    assert "webshare_pass" not in endpoint.label


def test_parse_preformatted_proxy_url_and_redact_secrets():
    endpoint = parse_proxy("http://user:p%40ss@1.2.3.4:8080")
    assert endpoint is not None
    assert endpoint.host == "1.2.3.4"
    assert endpoint.port == 8080
    assert endpoint.label == "1.2.3.4:8080"
    assert redact_proxy_text("Connect failed http://user:p%40ss@1.2.3.4:8080") == (
        "Connect failed http://***@1.2.3.4:8080"
    )
    assert redact_proxy_text("tunnel failed user:pass@1.2.3.4:8080") == (
        "tunnel failed ***@1.2.3.4:8080"
    )


def test_manager_quarantines_failed_proxy():
    manager = ProxyManager(
        source="1.1.1.1:80:u:p,2.2.2.2:80:u:p,3.3.3.3:80:u:p",
        cooldown_seconds=60,
    )
    first = manager.next()
    manager.mark_failed(first, "HTTP 429")
    second = manager.next()
    assert first is not None and second is not None
    assert second.url != first.url


def test_gmaps_client_rotates_proxy_after_429(monkeypatch):
    manager = ProxyManager(
        source="10.0.0.1:80:u:p,10.0.0.2:80:u:p,10.0.0.3:80:u:p",
        cooldown_seconds=60,
    )
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs.get("proxy"))
        if len(calls) < 3:
            return SimpleNamespace(status_code=429, text="")
        return SimpleNamespace(status_code=200, text="real-gmaps-payload")

    monkeypatch.setattr(gmaps_client, "get_proxy_manager", lambda: manager)
    monkeypatch.setattr(gmaps_client.requests, "get", fake_get)

    result = gmaps_client.fetch_single_page(
        keyword="restaurant",
        area_name="Downtown",
        lat=1.0,
        lon=2.0,
        retries=3,
        stop_event=_NeverStop(),
    )

    assert result == "real-gmaps-payload"
    assert len(calls) == 3
    assert len(set(calls)) == 3
    assert all("u:p@" in proxy for proxy in calls)

from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    # Bug fix #9: the product name is "LeadPulse" (the old expectation had a
    # "LeadPluse" typo and used strict dict equality even though /health
    # intentionally returns extra diagnostic fields).
    assert body["status"] == "active"
    assert body["service"] == "LeadPulse Harvester Pro"
    for key in (
        "supabase_connected",
        "neon_connected",
        "database_connected",
        "storage",
        "anonymous_lead_limit",
    ):
        assert key in body

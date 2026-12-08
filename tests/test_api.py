from fastapi.testclient import TestClient

from winback.api import app


def test_full_flow(store):
    client = TestClient(app)

    resp = client.post("/customers/import", json={"seed": True})
    assert resp.status_code == 200

    resp = client.get("/segments")
    assert resp.json()["segments"]["lapsed"] == 4

    resp = client.post("/campaigns", json={"name": "API", "segment": "lapsed", "dispatch": True})
    assert resp.status_code == 201
    campaign_id = resp.json()["campaign_id"]

    resp = client.get(f"/campaigns/{campaign_id}/report")
    assert resp.status_code == 200
    assert resp.json()["delivered"] == 4

    resp = client.post("/webhooks/whatsapp", json={"phone": "+911111111111", "text": "yes"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "converted"


def test_webhook_unknown_customer(store):
    client = TestClient(app)
    resp = client.post("/webhooks/whatsapp", json={"phone": "+900000000000", "text": "hi"})
    assert resp.status_code == 404


def test_campaign_not_found(store):
    client = TestClient(app)
    resp = client.get("/campaigns/does-not-exist/report")
    assert resp.status_code == 404


def test_webhook_dedupe(store):
    client = TestClient(app)
    client.post("/customers/import", json={"seed": True})
    client.post("/campaigns", json={"name": "dedupe", "segment": "lapsed", "dispatch": True})

    first = client.post(
        "/webhooks/whatsapp",
        json={"phone": "+911111111111", "text": "yes", "message_id": "wamid.1"},
    )
    second = client.post(
        "/webhooks/whatsapp",
        json={"phone": "+911111111111", "text": "yes", "message_id": "wamid.1"},
    )
    assert first.status_code == 200
    assert first.json().get("duplicate") is None
    assert second.status_code == 200
    assert second.json().get("duplicate") is True


def test_webhook_verify_challenge(store, monkeypatch):
    from winback.config import settings

    client = TestClient(app)
    params = {"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "abc"}

    assert client.get("/webhooks/whatsapp", params=params).status_code == 403

    monkeypatch.setattr(settings, "whatsapp_verify_token", "verify123")
    params["hub.verify_token"] = "verify123"
    resp = client.get("/webhooks/whatsapp", params=params)
    assert resp.status_code == 200
    assert resp.text == "abc"


def test_api_key_required(store, monkeypatch):
    from winback.config import settings

    monkeypatch.setattr(settings, "api_key", "secret")
    client = TestClient(app)

    assert client.post("/customers/import", json={"seed": True}).status_code == 401
    ok = client.post(
        "/customers/import", json={"seed": True}, headers={"x-api-key": "secret"}
    )
    assert ok.status_code == 200


def test_metrics_prometheus(store):
    client = TestClient(app)
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "winback_up 1" in resp.text

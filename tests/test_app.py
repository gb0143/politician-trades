import os

from fastapi.testclient import TestClient

from politrader.app.main import app

os.environ.setdefault("POLITRADER_DB", "data/politrader.db")

client = TestClient(app)


def test_health():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "counts" in body


def test_index():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Politrader" in resp.text
    assert "disclosure" in resp.text.lower()


def test_rankings():
    resp = client.get("/rankings?horizon=90&min_trades=1")
    assert resp.status_code == 200
    assert "Excess" in resp.text


def test_signals():
    resp = client.get("/signals")
    assert resp.status_code == 200
    assert "Signals" in resp.text
    assert "Entry" in resp.text


def test_api_signals_filter():
    resp = client.get("/api/signals?direction=BUY")
    assert resp.status_code == 200
    data = resp.json()
    assert all(d["direction"] == "BUY" for d in data)


def test_api_rankings():
    resp = client.get("/api/rankings?horizon=90&min_trades=1")
    assert resp.status_code == 200
    data = resp.json()
    assert data
    assert "excess_mean_return" in data[0]

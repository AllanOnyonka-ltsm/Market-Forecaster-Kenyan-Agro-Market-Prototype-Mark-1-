import pytest

from commodities import COMMODITIES
from enhanced_endpoints import _decision_logic

BASE = {
    "date": "2025-12-01",
    "admin1": "Nairobi",
    "market": "Wakulima (Nairobi)",
    "pricetype": "retail",
    "previous_month_price": 58.2,
}
FORECASTABLE = [c.symbol for c in COMMODITIES if c.forecastable]


@pytest.mark.parametrize("symbol", FORECASTABLE)
def test_router_symbol_works_for_predict_and_recommendations(client, symbol):
    alias = next(c.aliases[0] for c in COMMODITIES if c.symbol == symbol)
    prediction = client.post("/predict", json={**BASE, "commodity": alias})
    assert prediction.status_code == 200, prediction.text
    body = prediction.json()
    assert body["unreasonable"] is False
    assert "No price limit is configured" in body["note"]

    recommendation = client.post("/recommendations", json={
        "commodity": alias,
        "market": body["market"],
        "admin1": "Nairobi",
        "pricetype": "retail",
        "predicted_price": body["prediction_per_kg"],
        "previous_price": BASE["previous_month_price"],
        "lower_bound": body["lower_bound"],
        "upper_bound": body["upper_bound"],
        "confidence_label": body["confidence_label"],
        "unreasonable": body["unreasonable"],
    })
    assert recommendation.status_code == 200, recommendation.text


def test_unforecastable_crop_is_rejected(client):
    assert client.post("/predict", json={**BASE, "commodity": "maize"}).status_code == 400


@pytest.mark.parametrize("market", ["", "kakuma", "Atlantis"])
def test_empty_ambiguous_or_unknown_market_is_rejected(client, market):
    r = client.post("/predict", json={**BASE, "commodity": "onion", "market": market})
    assert r.status_code == 400


def test_market_match_ignores_case_and_returns_resolved_name(client):
    r = client.post("/predict", json={**BASE, "commodity": "onion", "market": "nairobi"})
    assert r.json()["market"] == "Nairobi"


def test_explainability_returns_shap_values(client):
    r = client.post("/explainability", json={**BASE, "commodity": "tomatoes"})
    assert r.status_code == 200, r.text
    factors = r.json()["top_influencing_factors"]
    assert len(factors) == 5
    assert factors[0]["importance"] >= factors[-1]["importance"]


def test_format_returns_message(client):
    r = client.post("/format", json={"format_type": "whatsapp", "prediction_data": {"commodity": "onion"}})
    assert r.status_code == 200
    assert r.json()["formatted_message"].isascii()


@pytest.mark.parametrize("path", ["/impact-stats", "/micro-market", "/feedback"])
def test_fabricating_routes_are_gone(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/webhook", "/predict", "/recommendations", "/format", "/explainability"])
def test_post_routes_require_api_key(client, path):
    assert client.post(path, json={}, headers={"X-API-Key": "wrong"}).status_code == 401


def test_missing_server_key_fails_closed(client, monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "")
    assert client.post("/webhook", json={"from_number": "x", "body": "hi"}).status_code == 503


def test_rate_limit(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "0")
    assert client.post("/webhook", json={"from_number": "x", "body": "hi"}).status_code == 429


def test_webhook_body_length_is_capped(client):
    r = client.post("/webhook", json={"from_number": "x", "body": "a" * 1001})
    assert r.status_code == 422


def test_cors_does_not_reflect_unknown_origin(client):
    r = client.get("/", headers={"Origin": "https://example.org", "Cookie": "a=b"})
    assert "access-control-allow-origin" not in r.headers


@pytest.mark.parametrize("predicted,expected", [
    (130, ("hold", "soon")),
    (110, ("hold", "later")),
    (100, ("hold", "none")),
    (90, ("sell", "soon")),
    (70, ("sell", "immediate")),
])
def test_decision_logic(predicted, expected):
    assert _decision_logic(predicted, 100, predicted, predicted, "high", False)[:2] == expected

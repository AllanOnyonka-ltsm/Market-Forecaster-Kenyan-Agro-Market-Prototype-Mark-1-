import asyncio
import json
import logging

import httpx
import pytest

import gemini_client
import intent_router
from intent_router import Intent, build_response, rule_based_parse


@pytest.mark.parametrize("text,intent,symbol,quantity,unit", [
    ("Price of onions", Intent.PRICE_QUERY, "ONION", None, None),
    ("Bei ya mahindi?", Intent.PRICE_QUERY, "MAIZE", None, None),
    ("how much are tomatoes", Intent.PRICE_QUERY, "TOMATO", None, None),
    ("Sell 50 bags of maize", Intent.SELL_ORDER, "MAIZE", 50, "bags"),
    ("Uza magunia 50 ya mahindi", Intent.SELL_ORDER, "MAIZE", 50, "bags"),
    ("Buy 10 bags of potatoes", Intent.BUY_ORDER, "POTATO", 10, "bags"),
    ("Nunua magunia 10 ya viazi", Intent.BUY_ORDER, "POTATO", 10, "bags"),
    ("sell 50 kgs of maize", Intent.SELL_ORDER, "MAIZE", 50, "kgs"),
    ("sell 1,000 kg of maize", Intent.SELL_ORDER, "MAIZE", 1000, "kg"),
    ("sell 1,500 kg of maize", Intent.SELL_ORDER, "MAIZE", 1500, "kg"),
    ("uza mahindi", Intent.SELL_ORDER, "MAIZE", None, None),
    ("sell 0 bags of maize", Intent.SELL_ORDER, "MAIZE", None, None),
    ("hello sell 50 bags of maize", Intent.SELL_ORDER, "MAIZE", 50, "bags"),
    ("bei ya nyanya sasa", Intent.PRICE_QUERY, "TOMATO", None, None),
    ("habari", Intent.GREETING, None, None, None),
])
def test_rule_based_parse(text, intent, symbol, quantity, unit):
    p = rule_based_parse(text)
    assert (p.intent, p.symbol, p.quantity, p.unit) == (intent, symbol, quantity, unit)


def test_unforecastable_price_query_says_so():
    assert "not available" in build_response(rule_based_parse("price of maize"))["sms"]


def test_order_without_quantity_asks_for_it():
    assert build_response(rule_based_parse("uza mahindi"))["sms"].startswith("How much?")


def _fallback_with(monkeypatch, reply):
    async def fake(prompt, max_tokens):
        return json.dumps(reply)

    monkeypatch.setattr(intent_router, "gemini", fake)
    return asyncio.run(intent_router.llm_fallback("something fuzzy"))


def test_llm_null_string_becomes_none(monkeypatch):
    p = _fallback_with(monkeypatch, {"intent": "PRICE_QUERY", "symbol": "null"})
    assert p.symbol is None and p.via_llm


@pytest.mark.parametrize("field,value", [("symbol", "GOLD"), ("quantity", -1), ("unit", "lorries")])
def test_llm_invalid_output_is_rejected(monkeypatch, field, value):
    p = _fallback_with(monkeypatch, {"intent": "SELL_ORDER", field: value})
    assert p.intent == Intent.UNKNOWN


def test_gemini_http_error_is_logged_without_key(monkeypatch, caplog):
    seen = {}

    async def fake_post(self, url, headers, json):
        seen.update(url=url, headers=headers)
        return httpx.Response(429, request=httpx.Request("POST", url))

    monkeypatch.setenv("GEMINI_API_KEY", "placeholder-key")
    monkeypatch.setenv("GEMINI_MODEL", "placeholder-model")
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(gemini_client.gemini("hi")) is None
    assert "HTTP 429" in caplog.text
    assert "placeholder-key" not in caplog.text + seen["url"]
    assert seen["headers"] == {"x-goog-api-key": "placeholder-key"}

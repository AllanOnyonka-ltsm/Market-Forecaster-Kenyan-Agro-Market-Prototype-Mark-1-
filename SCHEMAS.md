# API schemas

All POST routes require the header `X-API-Key`. Errors: 401 wrong key, 429 rate limit, 503 server key not configured, 400 unknown market or commodity, 422 invalid body.

## POST /webhook

Request: `from_number` (string), `body` (string, at most 1000 characters).

```json
{"intent": "SELL_ORDER", "symbol": "MAIZE", "quantity": 50.0, "unit": "bags", "via_llm": false, "sms": null}
```

- `intent`: `GREETING`, `PRICE_QUERY`, `SELL_ORDER`, `BUY_ORDER`, `UNKNOWN`
- `symbol`: `ONION`, `TOMATO`, `POTATO`, `KALE`, `CABBAGE`, `BANANA`, `MAIZE`, `BEANS`, `WHEAT`, `RICE`, `SORGHUM`, `CASSAVA` or null
- `sms`: set when the bot should reply itself (menu, missing crop or quantity, crop without forecasts)

## POST /predict

| Field | Type | Required |
|-------|------|----------|
| `date` | `YYYY-MM-DD` | yes |
| `admin1` | string | yes |
| `market` | string, exact name or unique partial match | yes |
| `commodity` | string | yes |
| `pricetype` | `retail` or `wholesale` | yes |
| `previous_month_price` | number | yes |
| `price_3_months_ago`, `price_6_months_ago`, `price_ma_3`, `price_ma_6`, `price_vol_6` | number | no |

Response: `commodity`, `market` (resolved name), `date`, `prediction_per_kg`, `unit`, `market_type`, `previous_month_price`, `confidence_label` (`high`, `medium`, `low`), `interval_level_pct` (the percentile span of the tree predictions), `error_margin`, `lower_bound`, `upper_bound`, `unreasonable`, `note`.

## POST /recommendations

Request: `commodity`, `market`, `admin1`, `pricetype`, `predicted_price`, `previous_price`, `lower_bound`, `upper_bound`, `confidence_label`, `unreasonable`.

Response: `commodity`, `market`, `action` (`sell`, `hold`, `monitor`), `urgency` (`immediate`, `soon`, `later`, `none`), `price_trend` (`rising`, `falling`, `stable`), `trend_pct`, `model_confidence`, `reasons`, `farmer_message`, `rationale`.

## POST /explainability

Request: same as `/predict`.

Response: `commodity`, `market`, `predicted_price`, `top_influencing_factors` (five items with `factor`, `raw_name`, `shap_value`, `importance`, `direction`), `explanation_summary`, `confidence_factors` (`confidence_label`, `shap_base_value`, `fields_estimated`).

## POST /format

Request: `prediction_data` (a `/predict` response), `format_type` (`sms`, `whatsapp`, `bulletin`).

Response: `format_type`, `formatted_message`, `character_count`, `estimated_cost`.

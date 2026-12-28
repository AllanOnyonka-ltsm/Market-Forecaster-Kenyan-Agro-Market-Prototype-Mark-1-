# Node.js integration guide

The Node.js layer receives the WhatsApp message, validates the Twilio signature, calls this API with `X-API-Key`, and forwards orders to the trading engine.

1. `POST /webhook` with the message. If `sms` is set, reply with it.
2. For `SELL_ORDER` or `BUY_ORDER` with a `symbol` and `quantity`, send the order to the engine.
3. For `PRICE_QUERY` on a forecastable crop, call `POST /predict`, then `POST /recommendations` with the forecast, and reply with `farmer_message`.

```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -d '{"from_number": "+254700000000", "body": "Bei ya nyanya"}'
```

Field-level detail is in [SCHEMAS.md](SCHEMAS.md). Configuration is in [README.md](README.md).

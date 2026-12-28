# CropEx: Kenyan Agro Market Price Forecaster

A FastAPI service that forecasts Kenyan crop prices with a Random Forest model, turns a forecast into sell or hold advice, and classifies English or Swahili WhatsApp messages for a trading engine.

```
WhatsApp -> Node.js layer -> Python API (this repo) -> trading engine
```

## Quick start

Python 3.12 is required.

```bash
cp .env.example .env
cd price_api
pip install -r requirements.txt
uvicorn app:app --reload
```

Interactive docs are served at `http://localhost:8000/docs`.

## Configuration

| Variable | Required | Purpose |
|----------|----------|---------|
| `SERVICE_API_KEY` | yes | Clients send it as `X-API-Key`. POST routes return 503 while it is unset. |
| `GEMINI_API_KEY` | no | LLM intent fallback and farmer messages. |
| `GEMINI_MODEL` | with the key | A Flash model your key can currently call. |
| `ALLOWED_ORIGINS` | no | Comma-separated CORS origins. Empty allows none. |
| `RATE_LIMIT_PER_MINUTE` | no | Requests per key per worker process, default 15. |

Without Gemini, rule-based intent parsing still works and recommendations use a template message.

## Endpoints

| Route | Purpose |
|-------|---------|
| `GET /` | Supported commodities and markets |
| `POST /webhook` | Classify a WhatsApp message |
| `POST /predict` | Forecast a price |
| `POST /recommendations` | Sell, hold or monitor advice |
| `POST /explainability` | SHAP contributions for a forecast |
| `POST /format` | SMS, WhatsApp or bulletin text |

Request and response shapes are in [SCHEMAS.md](SCHEMAS.md). Node.js integration notes are in [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md).

Forecasts cover onions, tomatoes, potatoes, kale, cabbage and bananas.

## Known limitations

- `prediction_per_kg` is labelled per kg, but the model is fed package units (for example 64 KG for tomatoes) and bananas use `Unit`. Confirm the training target's normalization before relying on absolute values.
- No per-kg price limits are configured, so `unreasonable` is always `false`.
- The latitudes of the three Dadaab markets are about 11 degrees north, which is outside Kenya. They need checking against the training data.
- Rate limiting is held in process memory.
- Twilio signature validation belongs in the Node.js layer and is not part of this repo.
- There is no monitoring or persistence.

## Development

```bash
pip install -r price_api/requirements-dev.txt
pytest price_api/tests
```

Dependencies are locked with hashes. After editing a `.in` file, regenerate from `price_api/`:

```bash
uv pip compile requirements.in --generate-hashes --universal --python-version 3.12 -o requirements.txt
uv pip compile requirements-dev.in --generate-hashes --universal --python-version 3.12 -o requirements-dev.txt
```

The model artifacts were saved with the scikit-learn version in `price_api/artifacts/sklearn_version.txt`; the service refuses to start on any other version.

## Deployment

`render.yaml` defines the Render service. To run the same server elsewhere, from `price_api/`:

```bash
gunicorn -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000 app:app
```

Docker, built from the repository root:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY price_api/ .
RUN pip install -r requirements.txt
CMD ["gunicorn", "-w", "4", "-k", "uvicorn.workers.UvicornWorker", "-b", "0.0.0.0:8000", "app:app"]
```

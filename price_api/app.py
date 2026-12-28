import logging
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import sklearn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from commodities import FORECASTABLE_ALIASES, resolve_commodity
from enhanced_endpoints import (
    ConfidenceLabel,
    RecommendationRequest,
    RecommendationResponse,
    get_recommendations,
    interval_confidence,
)
from explainability import explain
from intent_router import build_response, parse_intent
from security import require_api_key

load_dotenv()

logger = logging.getLogger(__name__)
if not os.getenv("GEMINI_API_KEY"):
    logger.warning("GEMINI_API_KEY is not set: LLM intent parsing and messages are disabled")

ARTIFACTS = Path(__file__).parent / "artifacts"

# scikit-learn does not support unpickling models across versions.
TRAINED_SKLEARN_VERSION = (ARTIFACTS / "sklearn_version.txt").read_text().strip()
if sklearn.__version__ != TRAINED_SKLEARN_VERSION:
    raise RuntimeError(
        f"Model artifacts need scikit-learn {TRAINED_SKLEARN_VERSION}, found {sklearn.__version__}"
    )

model = joblib.load(ARTIFACTS / "random_forest_price_model.pkl")
label_encoders = joblib.load(ARTIFACTS / "label_encoders.pkl")
feature_columns = list(joblib.load(ARTIFACTS / "feature_columns.pkl"))

FEATURE_ORDER = [
    "admin1", "market", "latitude", "longitude", "category", "commodity", "unit",
    "pricetype", "year", "month", "quarter", "sin_month", "cos_month", "price_lag_1",
    "price_lag_3", "price_lag_6", "price_ma_3", "price_ma_6", "price_vol_6",
]
if feature_columns != FEATURE_ORDER:
    raise RuntimeError(f"Unexpected model feature order: {feature_columns}")

INTERVAL_LEVEL_PCT = 90

MARKET_COORDS: dict[str, tuple[float, float]] = {
    "Dagahaley (Daadab)":              (11.3577,  40.3740),
    "Dandora (Nairobi)":               (-1.2529,  36.8893),
    "Eldoret town (Uasin Gishu)":      (0.5196,   35.2697),
    "Ethiopia (Kakuma)":               (3.7149,   34.8716),
    "Garissa town (Garissa)":          (-0.4532,  39.6460),
    "Hagadera (Daadab)":               (11.4007,  40.3627),
    "HongKong (Kakuma)":               (3.7149,   34.8716),
    "IFO (Daadab)":                    (11.5038,  40.7257),
    "Illbissil Food Market (Kajiado)": (-2.0177,  36.9023),
    "Kaanwa (Tharaka Nithi)":          (0.3000,   37.9000),
    "Kakuma 2":                        (3.7149,   34.8716),
    "Kakuma 3":                        (3.7149,   34.8716),
    "Kakuma 4":                        (3.7149,   34.8716),
    "Kalahari (Mombasa)":              (-4.0500,  39.6700),
    "Kalobeyei (Village 1)":           (3.8000,   34.8500),
    "Kalobeyei (Village 2)":           (3.8000,   34.8500),
    "Kalobeyei (Village 3)":           (3.8000,   34.8500),
    "Kangemi (Nairobi)":               (-1.2570,  36.7330),
    "Karatina (Nyeri)":                (-0.4818,  37.1255),
    "Kathonzweni (Makueni)":           (-1.9000,  37.5000),
    "Kawangware (Nairobi)":            (-1.2670,  36.7380),
    "Kibra (Nairobi)":                 (-1.3130,  36.7840),
    "Kibuye (Kisumu)":                 (-0.0917,  34.7500),
    "Kisumu":                          (-0.1022,  34.7617),
    "Kitengela (Kajiado)":             (-1.4767,  36.9614),
    "Kitui":                           (-1.3667,  38.0100),
    "Kongowea (Mombasa)":              (-4.0177,  39.7207),
    "Lodwar town":                     (3.1190,   35.5975),
    "Lomut (West Pokot)":              (1.6000,   35.3000),
    "Makutano (West Pokot)":           (1.2000,   35.1000),
    "Marigat town (Baringo)":          (0.4667,   35.9833),
    "Mathare (Nairobi)":               (-1.2610,  36.8510),
    "Mogadishu (Kakuma)":              (3.7149,   34.8716),
    "Mukuru (Nairobi)":                (-1.3190,  36.8710),
    "Nairobi":                         (-1.2921,  36.8219),
    "Nakuru":                          (-0.3031,  36.0800),
    "Takaba (Mandera)":                (3.8800,   41.1500),
    "Tala Centre Market (Machakos)":   (-1.3700,  37.3600),
    "Wakulima (Nairobi)":              (-1.2921,  36.8219),
    "Wakulima (Nakuru)":               (-0.3031,  36.0800),
}


class PredictRequest(BaseModel):
    date:                 str
    admin1:               str
    market:               str
    commodity:            str
    pricetype:            str
    previous_month_price: float

    # Omitted history is estimated from previous_month_price, which lowers confidence.
    price_3_months_ago: Optional[float] = None
    price_6_months_ago: Optional[float] = None
    price_ma_3:         Optional[float] = None
    price_ma_6:         Optional[float] = None
    price_vol_6:        Optional[float] = None


class PredictResponse(BaseModel):
    commodity:            str
    market:               str
    date:                 str
    prediction_per_kg:    float
    unit:                 str
    market_type:          str
    previous_month_price: float
    confidence_label:     ConfidenceLabel
    interval_level_pct:   int
    error_margin:         str
    lower_bound:          float
    upper_bound:          float
    unreasonable:         bool
    note:                 str


class FormatRequest(BaseModel):
    prediction_data: Dict
    format_type:     str
    language:        Optional[str] = "english"


class FormatResponse(BaseModel):
    format_type:       str
    formatted_message: str
    character_count:   int
    estimated_cost:    Optional[float] = None


class ExplainabilityResponse(BaseModel):
    commodity:                str
    market:                   str
    predicted_price:          float
    top_influencing_factors:  List[Dict[str, Any]]
    explanation_summary:      str
    confidence_factors:       Dict[str, Any]


class WebhookBody(BaseModel):
    from_number: str
    body:        str = Field(max_length=1000)


app = FastAPI(title="CropEx Price Prediction API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)

protected = [Depends(require_api_key)]


def _resolve_market(name: str) -> str:
    """Case-insensitive exact match, then a unique partial match."""
    s = name.strip().casefold()
    if s:
        for key in MARKET_COORDS:
            if key.casefold() == s:
                return key
        matches = [k for k in MARKET_COORDS if s in k.casefold()]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise HTTPException(
                status_code=400,
                detail=f"Ambiguous market '{name}'. Candidates: {sorted(matches)}",
            )
    raise HTTPException(
        status_code=400,
        detail=f"Unknown market '{name}'. Valid markets: {sorted(MARKET_COORDS)}",
    )


def build_feature_vector(req: PredictRequest):
    """
    Builds the feature vector in the model's training order.
    Missing price history is estimated from previous_month_price.
    Returns (X, estimated_fields) so confidence can be adjusted.
    """
    p         = req.previous_month_price
    estimated = []

    lag_1 = p
    lag_3 = req.price_3_months_ago if req.price_3_months_ago is not None else (estimated.append("price_lag_3") or p)
    lag_6 = req.price_6_months_ago if req.price_6_months_ago is not None else (estimated.append("price_lag_6") or p)
    ma_3  = req.price_ma_3         if req.price_ma_3         is not None else (estimated.append("price_ma_3")  or p)
    ma_6  = req.price_ma_6         if req.price_ma_6         is not None else (estimated.append("price_ma_6")  or p)
    vol_6 = req.price_vol_6        if req.price_vol_6        is not None else (estimated.append("price_vol_6") or 0.0)

    try:
        dt      = datetime.strptime(req.date, "%Y-%m-%d")
        year    = dt.year
        month   = dt.month
        quarter = (month - 1) // 3 + 1
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date '{req.date}'. Use YYYY-MM-DD.")

    sin_month = math.sin(2 * math.pi * month / 12)
    cos_month = math.cos(2 * math.pi * month / 12)

    market_key = _resolve_market(req.market)
    lat, lon   = MARKET_COORDS[market_key]

    commodity = resolve_commodity(req.commodity)
    if not commodity or not commodity.forecastable:
        raise HTTPException(
            status_code=400,
            detail=f"Commodity '{req.commodity}' not supported. Allowed: {FORECASTABLE_ALIASES}",
        )

    def encode(col: str, val: str) -> int:
        enc = label_encoders[col]
        try:
            return int(enc.transform([val])[0])
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid {col}: '{val}'. Valid: {list(enc.classes_)}"
            )

    pricetype_norm = req.pricetype.strip().capitalize()

    vector = [
        encode("admin1",    req.admin1.strip().title()),
        encode("market",    market_key),
        lat,
        lon,
        encode("category",  commodity.category),
        encode("commodity", commodity.model_name),
        encode("unit",      commodity.unit),
        encode("pricetype", pricetype_norm),
        year,
        month,
        quarter,
        sin_month,
        cos_month,
        lag_1,
        lag_3,
        lag_6,
        ma_3,
        ma_6,
        vol_6,
    ]

    return np.array(vector, dtype=float).reshape(1, -1), estimated


def confidence_for(pred: float, low: float, high: float, estimated: list) -> tuple[str, str]:
    label = interval_confidence(pred, low, high)
    if "price_ma_3" in estimated and label == "high":
        label = "medium"
    note = ""
    if estimated:
        note = (
            f"Estimated from previous_month_price: {', '.join(estimated)}. "
            "Pass price history fields for a more accurate forecast."
        )
    return label, note


def rf_interval(model, X):
    tree_preds = np.array([tree.predict(X)[0] for tree in model.estimators_])
    return (
        float(tree_preds.mean()),
        float(np.percentile(tree_preds, 5)),
        float(np.percentile(tree_preds, 95)),
    )


@app.get("/")
def root():
    return {
        "message": "CropEx - Kenyan Agro Market Price Prediction API",
        "endpoints": {
            "/predict":         "POST - Price prediction",
            "/recommendations": "POST - Actionable sell/hold recommendations",
            "/format":          "POST - Format for SMS / WhatsApp / bulletin",
            "/explainability":  "POST - SHAP prediction explanations",
            "/webhook":         "POST - Classify a WhatsApp message",
        },
        "example_request": {
            "date": "2025-12-05",
            "admin1": "Nairobi",
            "market": "Wakulima (Nairobi)",
            "commodity": "tomatoes",
            "pricetype": "retail",
            "previous_month_price": 58.2
        },
        "supported_commodities": FORECASTABLE_ALIASES,
        "supported_markets":     sorted(MARKET_COORDS),
    }


@app.post("/webhook", dependencies=protected)
async def webhook(payload: WebhookBody):
    """Classify a WhatsApp message into the payload the trading engine consumes."""
    parsed = await parse_intent(payload.body)
    return build_response(parsed)


@app.get("/predict")
def predict_info():
    return {
        "error":   "Method Not Allowed",
        "message": "Use POST /predict",
        "docs":    "/docs",
    }


@app.post("/predict", response_model=PredictResponse, dependencies=protected)
def predict(req: PredictRequest):
    X, estimated = build_feature_vector(req)
    pred, lo, hi = rf_interval(model, X)
    label, history_note = confidence_for(pred, lo, hi, estimated)

    return {
        "commodity":            req.commodity,
        "market":               _resolve_market(req.market),
        "date":                 req.date,
        "prediction_per_kg":    round(pred, 2),
        "unit":                 "kg",
        "market_type":          req.pricetype,
        "previous_month_price": req.previous_month_price,
        "confidence_label":     label,
        "interval_level_pct":   INTERVAL_LEVEL_PCT,
        "error_margin":         f"+-{round(hi - pred, 2)}",
        "lower_bound":          round(lo, 2),
        "upper_bound":          round(hi, 2),
        # No per-kg price limits exist yet; they have to come from the training prices.
        "unreasonable":         False,
        "note":                 " ".join(filter(None, [history_note, "No price limit is configured."])),
    }


@app.post("/recommendations", response_model=RecommendationResponse, dependencies=protected)
async def get_recommendations_endpoint(req: RecommendationRequest):
    return await get_recommendations(req)


@app.post("/format", response_model=FormatResponse, dependencies=protected)
def format_for_users(req: FormatRequest):
    fmt = req.format_type.lower()
    if fmt not in ["sms", "whatsapp", "bulletin"]:
        raise HTTPException(status_code=400,
            detail="Invalid format_type. Allowed: 'sms', 'whatsapp', 'bulletin'")

    commodity  = req.prediction_data.get("commodity", "N/A")
    market     = req.prediction_data.get("market", "N/A")
    prediction = req.prediction_data.get("prediction_per_kg", 0)
    date       = req.prediction_data.get("date", "N/A")
    prev_price = req.prediction_data.get("previous_month_price", 0)
    conf       = req.prediction_data.get("confidence_label", "not provided")
    note       = req.prediction_data.get("note", "")

    if fmt == "sms":
        msg  = f"{commodity} @ {market}: KES {prediction}/kg on {date}. Prev: KES {prev_price}/kg"
        cost = 0.50
    elif fmt == "whatsapp":
        msg = (
            f"*Market Price Forecast*\n\n"
            f"Commodity: {commodity}\n"
            f"Market: {market}\n"
            f"Date: {date}\n\n"
            f"Predicted Price: *KES {prediction}/kg*\n"
            f"Previous Price: KES {prev_price}/kg\n"
            f"Confidence: {conf}\n\n"
            f"{note}\n\n"
            f"_Powered by CropEx_"
        )
        cost = 0.0
    else:
        msg = (
            f"\nMARKET PRICE BULLETIN\n\n"
            f"Commodity:          {commodity.upper()}\n"
            f"Market Location:    {market}\n"
            f"Forecast Date:      {date}\n\n"
            f"PRICE FORECAST\n"
            f"Predicted Price:    KES {prediction} per kg\n"
            f"Previous Price:     KES {prev_price} per kg\n"
            f"Price Range:        KES {req.prediction_data.get('lower_bound', 0)} - "
            f"{req.prediction_data.get('upper_bound', 0)} per kg\n"
            f"Confidence Level:   {conf}\n\n"
            f"NOTES\n{note}\n\n"
            f"This forecast is provided as guidance only.\n"
            f"Report generated by CropEx Market Forecaster.\n"
        )
        cost = None

    return {
        "format_type":       fmt,
        "formatted_message": msg,
        "character_count":   len(msg),
        "estimated_cost":    cost,
    }


@app.post("/explainability", response_model=ExplainabilityResponse, dependencies=protected)
def get_explainability(req: PredictRequest):
    X, estimated = build_feature_vector(req)
    pred, lo, hi = rf_interval(model, X)
    label, _ = confidence_for(pred, lo, hi, estimated)
    base_value, factors = explain(model, feature_columns, X)

    summary = (
        f"The forecast of KES {pred:.0f}/kg for {req.commodity} at {req.market} "
        f"is most influenced by {factors[0]['factor'].lower()}, which "
        f"{factors[0]['direction']} relative to the model baseline of KES {base_value:.0f}/kg."
    )

    return {
        "commodity":               req.commodity,
        "market":                  _resolve_market(req.market),
        "predicted_price":         round(pred, 2),
        "top_influencing_factors": factors,
        "explanation_summary":     summary,
        "confidence_factors": {
            "confidence_label": label,
            "shap_base_value":  round(base_value, 2),
            "fields_estimated": estimated,
        },
    }

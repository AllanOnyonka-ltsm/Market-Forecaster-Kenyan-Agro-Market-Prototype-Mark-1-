from typing import List, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from commodities import resolve_commodity
from gemini_client import gemini

ConfidenceLabel = Literal["high", "medium", "low"]

WIDE_INTERVAL_RATIO = 0.35
MODERATE_INTERVAL_RATIO = 0.20


def interval_confidence(predicted: float, lower: float, upper: float) -> ConfidenceLabel:
    ratio = (upper - lower) / predicted if predicted > 0 else 1.0
    if ratio > WIDE_INTERVAL_RATIO:
        return "low"
    return "medium" if ratio > MODERATE_INTERVAL_RATIO else "high"


class RecommendationRequest(BaseModel):
    commodity: str
    market: str
    admin1: str
    pricetype: str
    predicted_price: float
    previous_price: float
    lower_bound: float
    upper_bound: float
    confidence_label: ConfidenceLabel
    unreasonable: bool


class RecommendationResponse(BaseModel):
    commodity: str
    market: str
    action: Literal["sell", "hold", "monitor"]
    urgency: Literal["immediate", "soon", "later", "none"]
    price_trend: Literal["rising", "falling", "stable"]
    trend_pct: float
    model_confidence: ConfidenceLabel
    reasons: List[str]
    farmer_message: str
    rationale: str


def _decision_logic(
    predicted: float,
    previous: float,
    lower: float,
    upper: float,
    reported: ConfidenceLabel,
    unreasonable: bool,
) -> tuple[str, str, str, str, list[str]]:
    """Returns (action, urgency, trend, model_confidence, reasons)."""
    trend_pct = ((predicted - previous) / previous) * 100

    if trend_pct > 5:
        trend = "rising"
    elif trend_pct < -5:
        trend = "falling"
    else:
        trend = "stable"

    from_interval = interval_confidence(predicted, lower, upper)
    if unreasonable or "low" in (reported, from_interval):
        conf = "low"
    elif "medium" in (reported, from_interval):
        conf = "medium"
    else:
        conf = "high"

    reasons: list[str] = []

    if conf == "low":
        action, urgency = "monitor", "later"
        reasons.append("Model confidence is low - treat this as a rough guide")
        if unreasonable:
            reasons.append("Predicted price is outside the configured limit - verify locally")
        if from_interval == "low":
            reasons.append(
                f"Wide price range (KES {lower:.0f}-{upper:.0f}/kg) signals market volatility"
            )
    elif trend == "rising":
        if trend_pct > 15:
            action, urgency = "hold", "soon"
            reasons.append(f"Strong price rise of {trend_pct:.1f}% expected - hold for now")
            reasons.append(f"Sell when prices peak near KES {upper:.0f}/kg")
        else:
            action, urgency = "hold", "later"
            reasons.append(f"Moderate rise of {trend_pct:.1f}% expected - no urgency to sell yet")
    elif trend == "falling":
        if trend_pct < -15:
            action, urgency = "sell", "immediate"
            reasons.append(f"Sharp drop of {abs(trend_pct):.1f}% forecast - sell before prices fall further")
        else:
            action, urgency = "sell", "soon"
            reasons.append(f"Prices expected to drop {abs(trend_pct):.1f}% - consider selling this week")
    else:
        action, urgency = "hold", "none"
        reasons.append("Prices are stable - no urgent action needed")

    reasons.append(
        f"Forecast range: KES {lower:.0f}-{upper:.0f}/kg "
        f"(currently KES {previous:.0f}/kg)"
    )

    return action, urgency, trend, conf, reasons


async def get_recommendations(req: RecommendationRequest) -> RecommendationResponse:
    commodity = resolve_commodity(req.commodity)
    if not commodity or not commodity.forecastable:
        raise HTTPException(400, f"Commodity '{req.commodity}' not supported.")
    if req.previous_price <= 0:
        raise HTTPException(400, "previous_price must be > 0")

    trend_pct = ((req.predicted_price - req.previous_price) / req.previous_price) * 100

    action, urgency, trend, conf, reasons = _decision_logic(
        req.predicted_price, req.previous_price,
        req.lower_bound, req.upper_bound,
        req.confidence_label, req.unreasonable,
    )

    prompt = f"""You are a market advisor for Kenyan farmers. Write a WhatsApp message (under 180 chars) for this prediction.

Crop: {req.commodity} | Market: {req.market} | Pricetype: {req.pricetype}
Predicted: KES {req.predicted_price:.0f}/kg | Previous: KES {req.previous_price:.0f}/kg | Change: {trend_pct:+.1f}%
Range: KES {req.lower_bound:.0f}-{req.upper_bound:.0f}/kg | Confidence: {conf}
Action: {action.upper()} ({urgency})

Use simple English with occasional Swahili (habari, bei, mazao). Do not use emojis.
Tell the farmer exactly what to do. Return ONLY the message."""

    farmer_msg = await gemini(prompt, max_tokens=120)
    if not farmer_msg:
        farmer_msg = (
            f"{req.commodity} @ {req.market}: KES {req.predicted_price:.0f}/kg forecast. "
            f"Trend: {trend_pct:+.1f}%. Recommendation: *{action.upper()}*."
        )

    rationale = (
        f"Price {'rising' if trend_pct > 0 else 'falling'} {abs(trend_pct):.1f}% "
        f"from KES {req.previous_price:.0f} to KES {req.predicted_price:.0f}/kg at {req.market}. "
        f"Model confidence: {conf}. Interval width: KES {req.upper_bound - req.lower_bound:.0f}/kg."
    )

    return RecommendationResponse(
        commodity=req.commodity,
        market=req.market,
        action=action,
        urgency=urgency,
        price_trend=trend,
        trend_pct=round(trend_pct, 2),
        model_confidence=conf,
        reasons=reasons,
        farmer_message=farmer_msg,
        rationale=rationale,
    )

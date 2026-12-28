import json
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from commodities import BY_SYMBOL, COMMODITIES, CROP_MAP
from gemini_client import gemini

logger = logging.getLogger(__name__)


class Intent(str, Enum):
    GREETING = "GREETING"
    PRICE_QUERY = "PRICE_QUERY"
    SELL_ORDER = "SELL_ORDER"
    BUY_ORDER = "BUY_ORDER"
    UNKNOWN = "UNKNOWN"


GREETINGS = {
    "hi", "hello", "hey", "hei",
    "jambo", "habari", "mambo", "sasa",
    "niaje", "salama", "vipi", "uko",
}

PRICE_KEYWORDS = {"price", "bei", "cost", "thamani", "ngapi", "market", "rate"}

MENU_TEXT = (
    "*CropEx* - Your Smart Market / Soko Lako\n\n"
    "*Check prices / Angalia bei:*\n"
    "  'Price of onions' / 'Bei ya vitunguu'\n\n"
    "*Sell crops / Uza mazao:*\n"
    "  'Sell 50 bags of maize' / 'Uza magunia 50 ya mahindi'\n\n"
    "*Buy crops / Nunua mazao:*\n"
    "  'Buy 10 bags of potatoes' / 'Nunua magunia 10 ya viazi'\n\n"
    "*Price forecasts / Utabiri wa bei:*\n"
    "Onions/Vitunguu, Tomatoes/Nyanya, Potatoes/Viazi,\n"
    "Kale/Sukuma, Cabbage/Kabichi, Bananas/Ndizi\n\n"
    "_Powered by CropEx Exchange_"
)


@dataclass
class ParsedIntent:
    intent: Intent
    symbol: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    raw_text: str = ""
    via_llm: bool = False


VERB_RE = re.compile(r"\b(sell|buy|uza|nunua)\b")
QUANTITY_RE = re.compile(
    r"(?<![\d,.\-])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d|,\d)"
    r"\s*(?:(bags?|sacks?|magunia|gunia|kgs?|tonnes?|crates?)\b)?"
)
SWAHILI_BAG_RE = re.compile(r"\b(?:magunia|gunia)\s*$")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def _find_crop(text: str) -> Optional[str]:
    return next((CROP_MAP[w] for w in _words(text) if w in CROP_MAP), None)


def _parse_quantity(text: str) -> tuple[Optional[float], Optional[str]]:
    match = QUANTITY_RE.search(text)
    if not match:
        return None, None
    quantity = float(match.group(1).replace(",", ""))
    if quantity <= 0:
        return None, None
    unit = match.group(2)
    if unit in ("magunia", "gunia") or (not unit and SWAHILI_BAG_RE.search(text[:match.start()])):
        unit = "bags"
    return quantity, unit or "bags"


def rule_based_parse(text: str) -> Optional[ParsedIntent]:
    t = text.strip().lower()
    tokens = set(_words(t))
    asks_price = bool(tokens & PRICE_KEYWORDS) or "how much" in t

    verb = VERB_RE.search(t)
    if verb:
        rest = t[verb.end():]
        quantity, unit = _parse_quantity(rest)
        if quantity is not None or not asks_price:
            intent = Intent.SELL_ORDER if verb.group(1) in ("sell", "uza") else Intent.BUY_ORDER
            return ParsedIntent(
                intent=intent,
                symbol=_find_crop(rest) or _find_crop(t),
                quantity=quantity,
                unit=unit,
                raw_text=text,
            )

    symbol = _find_crop(t)
    if asks_price or symbol:
        return ParsedIntent(intent=Intent.PRICE_QUERY, symbol=symbol, raw_text=text)

    if tokens & GREETINGS:
        return ParsedIntent(intent=Intent.GREETING, raw_text=text)

    return None


class LLMIntent(BaseModel):
    intent: Intent
    symbol: Optional[Literal[tuple(c.symbol for c in COMMODITIES)]] = None
    quantity: Optional[float] = Field(None, gt=0, allow_inf_nan=False)
    unit: Optional[Literal["bags", "kg", "tonnes", "crates"]] = None

    @field_validator("symbol", "quantity", "unit", mode="before")
    @classmethod
    def null_string(cls, value):
        return None if value == "null" else value


FALLBACK_PROMPT_TEMPLATE = """You are an intent parser for CropEx, an agricultural trading platform in Kenya.

Classify this farmer WhatsApp message: "{text}"

Return ONLY valid JSON, no markdown, no explanation:
{{"intent": "GREETING|PRICE_QUERY|SELL_ORDER|BUY_ORDER|UNKNOWN", "symbol": "{symbols}|null", "quantity": number_or_null, "unit": "bags|kg|tonnes|crates|null"}}

Swahili: mahindi=MAIZE, nyanya=TOMATO, viazi=POTATO, maharagwe=BEANS, ngano=WHEAT, mchele=RICE, mtama=SORGHUM, vitunguu=ONION, muhogo=CASSAVA, sukuma=KALE, kabichi=CABBAGE, ndizi=BANANA. uza=sell, nunua=buy"""


async def llm_fallback(text: str) -> ParsedIntent:
    prompt = FALLBACK_PROMPT_TEMPLATE.format(text=text, symbols="|".join(BY_SYMBOL))
    raw = await gemini(prompt, max_tokens=80)
    if not raw:
        return ParsedIntent(intent=Intent.UNKNOWN, raw_text=text)

    try:
        clean = raw.replace("```json", "").replace("```", "").strip()
        parsed = LLMIntent.model_validate(json.loads(clean))
    except (json.JSONDecodeError, ValidationError) as exc:
        logger.warning("Gemini intent reply rejected: %s", type(exc).__name__)
        return ParsedIntent(intent=Intent.UNKNOWN, raw_text=text)

    return ParsedIntent(raw_text=text, via_llm=True, **parsed.model_dump())


async def parse_intent(text: str) -> ParsedIntent:
    """Rules first; the LLM is only used when they cannot classify the message."""
    result = rule_based_parse(text)
    if result is not None:
        return result
    return await llm_fallback(text)


def build_response(p: ParsedIntent) -> dict:
    """Payload for the trading engine; `sms` is set when the bot should reply itself."""
    base = {
        "intent": p.intent,
        "symbol": p.symbol,
        "quantity": p.quantity,
        "unit": p.unit,
        "via_llm": p.via_llm,
        "sms": None,
    }
    is_order = p.intent in (Intent.SELL_ORDER, Intent.BUY_ORDER)

    if p.intent == Intent.GREETING:
        base["sms"] = MENU_TEXT
    elif p.intent == Intent.PRICE_QUERY and not p.symbol:
        base["sms"] = (
            "Which crop do you want prices for? / Unataka bei ya zao gani?\n"
            "E.g: 'Price of onions' or 'Bei ya vitunguu'"
        )
    elif p.intent == Intent.PRICE_QUERY and not BY_SYMBOL[p.symbol].forecastable:
        base["sms"] = (
            f"Price forecasts for {p.symbol.title()} are not available yet. / "
            "Utabiri wa bei ya zao hili haupatikani bado."
        )
    elif is_order and not p.symbol:
        base["sms"] = (
            "Which crop? / Unauza au unanunua zao gani?\n"
            "Try: 'Sell 50 bags of *maize*' or 'Uza magunia 50 ya *mahindi*'"
        )
    elif is_order and p.quantity is None:
        base["sms"] = (
            "How much? / Kiasi gani?\n"
            "Try: 'Sell 50 bags of maize' or 'Uza magunia 50 ya mahindi'"
        )
    elif p.intent == Intent.UNKNOWN:
        base["sms"] = f"Sijui hiyo / I didn't understand.\n\n{MENU_TEXT}"

    return base

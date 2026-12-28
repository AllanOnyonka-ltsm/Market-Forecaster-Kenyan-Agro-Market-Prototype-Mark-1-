from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Commodity:
    symbol: str
    aliases: tuple[str, ...]
    model_name: Optional[str] = None
    unit: Optional[str] = None
    category: Optional[str] = None

    @property
    def forecastable(self) -> bool:
        return self.model_name is not None


VEGETABLES = "vegetables and fruits"
TUBERS = "cereals and tubers"

COMMODITIES = (
    Commodity("ONION", ("onion", "onions", "vitunguu"), "Onions (dry)", "13 KG", VEGETABLES),
    Commodity("TOMATO", ("tomato", "tomatoes", "nyanya"), "Tomatoes", "64 KG", VEGETABLES),
    Commodity("POTATO", ("potato", "potatoes", "viazi"), "Potatoes (Irish)", "50 KG", TUBERS),
    Commodity("KALE", ("kale", "sukuma"), "Kale", "50 KG", VEGETABLES),
    Commodity("CABBAGE", ("cabbage", "cabbages", "kabichi"), "Cabbage", "126 KG", VEGETABLES),
    Commodity("BANANA", ("banana", "bananas", "ndizi"), "Bananas", "Unit", TUBERS),
    Commodity("MAIZE", ("maize", "corn", "mahindi")),
    Commodity("BEANS", ("bean", "beans", "maharagwe")),
    Commodity("WHEAT", ("wheat", "ngano")),
    Commodity("RICE", ("rice", "mchele", "wali")),
    Commodity("SORGHUM", ("sorghum", "mtama")),
    Commodity("CASSAVA", ("cassava", "muhogo")),
)

BY_SYMBOL = {c.symbol: c for c in COMMODITIES}
CROP_MAP = {alias: c.symbol for c in COMMODITIES for alias in c.aliases}
FORECASTABLE_ALIASES = sorted(a for c in COMMODITIES if c.forecastable for a in c.aliases)


def resolve_commodity(name: str) -> Optional[Commodity]:
    symbol = CROP_MAP.get(name.strip().lower())
    return BY_SYMBOL[symbol] if symbol else None

from functools import lru_cache

import numpy as np
import shap

FEATURE_LABELS = {
    "price_lag_1": "Previous month price",
    "commodity": "Crop type",
    "market": "Market location",
    "admin1": "Region / County",
    "pricetype": "Price type (retail vs wholesale)",
    "month": "Month of year",
    "year": "Year",
    "quarter": "Season / Quarter",
}
TOP_FACTORS = 5


@lru_cache(maxsize=1)
def _explainer(model) -> shap.TreeExplainer:
    return shap.TreeExplainer(model)


def explain(model, feature_columns: list, X) -> tuple[float, list[dict]]:
    """Return the SHAP baseline and the largest per-feature contributions for one row."""
    explainer = _explainer(model)
    values = explainer.shap_values(X)[0]
    base_value = float(np.ravel(explainer.expected_value)[0])
    total = float(np.abs(values).sum())

    factors = [
        {
            "factor": FEATURE_LABELS.get(name, name.replace("_", " ").title()),
            "raw_name": name,
            "shap_value": round(float(value), 4),
            "importance": round(abs(float(value)) / total, 4) if total else 0.0,
            "direction": "raises price" if value > 0 else "lowers price" if value < 0 else "neutral",
        }
        for name, value in zip(feature_columns, values)
    ]
    factors.sort(key=lambda f: f["importance"], reverse=True)
    return base_value, factors[:TOP_FACTORS]

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


async def gemini(prompt: str, max_tokens: int = 200) -> Optional[str]:
    """Return the model's text, or None (with a logged reason) if it is unavailable."""
    key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_MODEL", "")
    if not key or not model:
        logger.warning("Gemini skipped: GEMINI_API_KEY and GEMINI_MODEL must both be set")
        return None

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.3},
    }

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.post(
                f"{GEMINI_BASE_URL}/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json=payload,
            )
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except httpx.HTTPStatusError as exc:
        logger.warning("Gemini request failed: HTTP %s", exc.response.status_code)
    except httpx.HTTPError as exc:
        logger.warning("Gemini request failed: %s", type(exc).__name__)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("Gemini reply could not be read: %s", type(exc).__name__)
    return None

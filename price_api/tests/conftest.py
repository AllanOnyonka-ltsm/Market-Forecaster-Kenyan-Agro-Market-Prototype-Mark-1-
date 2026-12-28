import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Set before the app imports so a developer's .env cannot leak real credentials into tests.
os.environ["SERVICE_API_KEY"] = "test-service-key"
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_MODEL"] = ""
os.environ["ALLOWED_ORIGINS"] = ""

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app, headers={"X-API-Key": "test-service-key"})

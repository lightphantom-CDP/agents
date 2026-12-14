from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from lii.config import Settings
from lii.main import create_app
from lii.platform import Platform
from lii_controller.awc_adapter import AwcAdapter
from lii_controller.controller import Controller

CONTROLLER_TOKEN = "test-controller-token"
TELEMETRY_TOKEN = "test-telemetry-token"


def human(user: str, role: str) -> dict[str, str]:
    return {"X-LII-User": user, "X-LII-Role": role}


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        db_path=":memory:",
        vdr_storage_dir=str(tmp_path / "vdr"),
        qdrant_location=":memory:",
        wazuh_log_path=str(tmp_path / "siem" / "lii-security.json"),
        wazuh_syslog_host="",
        controller_token=CONTROLLER_TOKEN,
        telemetry_token=TELEMETRY_TOKEN,
        mlflow_tracking_uri="",
        llm_base_url="",
        ingest_mode="observe",
    )


@pytest.fixture
def platform(settings) -> Platform:
    return Platform(settings)


@pytest.fixture
def client(platform) -> TestClient:
    return TestClient(create_app(platform=platform))


@pytest.fixture
def controller(client, monkeypatch) -> Controller:
    monkeypatch.delenv("AWC_VERIFIED_CAPABILITIES", raising=False)
    ctl_client = TestClient(client.app, headers={"Authorization": f"Bearer {CONTROLLER_TOKEN}"})
    return Controller(ctl_client, adapter=AwcAdapter())


@pytest.fixture
def telemetry_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TELEMETRY_TOKEN}"}

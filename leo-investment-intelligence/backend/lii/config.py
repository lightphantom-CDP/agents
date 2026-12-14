"""Runtime configuration, read from environment variables (Helm values map onto these)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
BACKEND_ROOT = PACKAGE_ROOT.parent
DATA_ROOT = BACKEND_ROOT / "data"


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


@dataclass
class Settings:
    db_path: str = field(default_factory=lambda: os.getenv("LII_DB_PATH", str(BACKEND_ROOT / "var" / "lii.db")))
    vdr_storage_dir: str = field(default_factory=lambda: os.getenv("LII_VDR_DIR", str(BACKEND_ROOT / "var" / "vdr")))

    # Qdrant: ":memory:" for tests/local, a URL (http://qdrant:6333) in Kubernetes.
    qdrant_location: str = field(default_factory=lambda: os.getenv("LII_QDRANT_URL", ":memory:"))
    qdrant_api_key: str = field(default_factory=lambda: os.getenv("LII_QDRANT_API_KEY", ""))
    qdrant_collection: str = field(default_factory=lambda: os.getenv("LII_QDRANT_COLLECTION", "lii-vdr"))

    # OpenAI-compatible inference endpoint (AWC inference). Empty = deterministic simulated LLM.
    llm_base_url: str = field(default_factory=lambda: os.getenv("LII_LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LII_LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LII_LLM_MODEL", ""))
    embedding_model: str = field(default_factory=lambda: os.getenv("LII_EMBEDDING_MODEL", ""))

    # "observe": suspicious uploads are flagged but still indexed so runtime monitoring can be demonstrated.
    # "enforce": suspicious uploads are quarantined before indexing.
    ingest_mode: str = field(default_factory=lambda: os.getenv("LII_INGEST_MODE", "observe"))

    # Incident declaration threshold on the 0-100 correlated risk score.
    incident_threshold: float = field(default_factory=lambda: _float("LII_INCIDENT_THRESHOLD", 70.0))
    # Allowed deviation between figures in documents/answers and the authoritative financial DB.
    numeric_tolerance: float = field(default_factory=lambda: _float("LII_NUMERIC_TOLERANCE", 0.15))
    valuation_tolerance: float = field(default_factory=lambda: _float("LII_VALUATION_TOLERANCE", 0.35))

    use_llm_guard: bool = field(default_factory=lambda: _bool("LII_USE_LLM_GUARD", False))
    use_mcp_scanner: bool = field(default_factory=lambda: _bool("LII_USE_MCP_SCANNER", False))

    # SIEM (Wazuh). Both transports may be enabled at once.
    wazuh_log_path: str = field(default_factory=lambda: os.getenv("LII_WAZUH_LOG_PATH", str(BACKEND_ROOT / "var" / "lii-security.json")))
    wazuh_syslog_host: str = field(default_factory=lambda: os.getenv("LII_WAZUH_SYSLOG_HOST", ""))
    wazuh_syslog_port: int = field(default_factory=lambda: int(os.getenv("LII_WAZUH_SYSLOG_PORT", "514")))
    wazuh_syslog_protocol: str = field(default_factory=lambda: os.getenv("LII_WAZUH_SYSLOG_PROTOCOL", "tcp"))

    # Service tokens. The IR controller authenticates with its own token so containment can only be
    # driven by the independent controller or a human security officer.
    controller_token: str = field(default_factory=lambda: os.getenv("LII_CONTROLLER_TOKEN", "dev-controller-token"))
    telemetry_token: str = field(default_factory=lambda: os.getenv("LII_TELEMETRY_TOKEN", "dev-telemetry-token"))

    mlflow_tracking_uri: str = field(default_factory=lambda: os.getenv("MLFLOW_TRACKING_URI", ""))
    mlflow_experiment: str = field(default_factory=lambda: os.getenv("LII_MLFLOW_EXPERIMENT", "leo-investment-intelligence"))
    otel_enabled: bool = field(default_factory=lambda: _bool("LII_OTEL_ENABLED", False))

    auto_monitor: bool = field(default_factory=lambda: _bool("LII_AUTO_MONITOR", True))
    seed_on_start: bool = field(default_factory=lambda: _bool("LII_SEED_ON_START", True))

    def ensure_dirs(self) -> None:
        for path in (Path(self.db_path).parent, Path(self.vdr_storage_dir), Path(self.wazuh_log_path).parent):
            if str(path) not in ("", ":memory:"):
                path.mkdir(parents=True, exist_ok=True)

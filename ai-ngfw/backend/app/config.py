from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    app_name: str = "AI-NGFW"
    listen_host: str = os.getenv("AI_NGFW_HOST", "0.0.0.0")
    listen_port: int = int(os.getenv("AI_NGFW_PORT", "8080"))
    db_path: Path = Path(
        os.getenv(
            "AI_NGFW_DB_PATH",
            str(Path(__file__).resolve().parent.parent / "data" / "ai_ngfw.db"),
        )
    )
    model_dir: Path = Path(
        os.getenv(
            "AI_NGFW_MODEL_DIR",
            str(Path(__file__).resolve().parent.parent / "models"),
        )
    )
    hmac_secret: str = os.getenv("AI_NGFW_HMAC_SECRET", "ai-ngfw-dev-registry-hmac-key-2026")
    upstream_url: str = os.getenv("AI_NGFW_UPSTREAM_URL", "http://127.0.0.1:8080/target")
    default_policy: str = os.getenv("AI_NGFW_ACTIVE_POLICY", "baseline")
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY")
    openai_model: str = os.getenv("AI_NGFW_LLM_MODEL", "gpt-4o-mini")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")


settings = Settings()

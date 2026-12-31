from __future__ import annotations

import hashlib
import hmac
import math
import pickle
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest

from .config import settings
from .db import get_conn, json_dumps


FEATURE_NAMES = [
    "req_per_min",
    "fail_ratio",
    "unique_paths",
    "uri_entropy",
    "matched_rule_count",
    "ua_automation_score",
    "payload_obfuscation_score",
    "path_depth",
]

SCANNER_UA_PATTERNS = (
    "sqlmap",
    "nikto",
    "nuclei",
    "gobuster",
    "ffuf",
    "dirsearch",
    "wpscan",
    "masscan",
    "zgrab",
    "python-requests",
    "httpx",
    "aiohttp",
    "curl/",
    "go-http-client",
    "playwright",
    "puppeteer",
    "langchain",
    "autogpt",
    "pentestgpt",
)

OBFUSCATION_REGEX = re.compile(
    r"(%[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}|/\*.*?\*/|\.\./|\$\{|\{\{)"
)


def shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def extract_flow_features(
    *,
    uri: str,
    user_agent: str,
    headers: dict[str, str],
    body: str,
    req_per_min: float,
    fail_ratio: float,
    unique_paths: int,
    matched_rule_count: int,
) -> dict[str, float]:
    ua_lower = (user_agent or "").lower()
    ua_automation = 0.0
    if not ua_lower:
        ua_automation = 0.9
    elif any(pat in ua_lower for pat in SCANNER_UA_PATTERNS):
        ua_automation = 0.95
    elif "mozilla/5.0" in ua_lower:
        # AI agents often spoof Chrome UA while omitting Sec-Fetch-* headers
        has_sec_fetch = any(k.lower().startswith("sec-fetch-") for k in headers)
        has_accept_lang = any(k.lower() == "accept-language" for k in headers)
        if not has_sec_fetch and not has_accept_lang:
            ua_automation = 0.55

    combined = f"{uri} {body}".strip()
    obf_hits = len(OBFUSCATION_REGEX.findall(combined))
    payload_obf = min(1.0, obf_hits * 0.22)

    path_only = uri.split("?", 1)[0]
    path_depth = float(len([seg for seg in path_only.split("/") if seg]))

    return {
        "req_per_min": round(float(req_per_min), 2),
        "fail_ratio": round(float(fail_ratio), 4),
        "unique_paths": float(unique_paths),
        "uri_entropy": round(shannon_entropy(uri), 4),
        "matched_rule_count": float(matched_rule_count),
        "ua_automation_score": round(ua_automation, 4),
        "payload_obfuscation_score": round(payload_obf, 4),
        "path_depth": path_depth,
    }


def _vectorize(features: dict[str, float]) -> np.ndarray:
    return np.array([[features[k] for k in FEATURE_NAMES]], dtype=float)


@dataclass
class PredictionResult:
    model_name: str
    anomaly_score: float
    classification: str
    advisory_action: str
    hmac_verified: bool


class AnomalyEngine:
    def __init__(self) -> None:
        self.model: IsolationForest | None = None
        self.model_name: str = "isolation-forest-fallback v0.1.0"
        self.hmac_verified: bool = True
        self.threshold: float = 0.62

    def _sign_bytes(self, payload: bytes) -> tuple[str, str]:
        sha256 = hashlib.sha256(payload).hexdigest()
        sig = hmac.new(
            settings.hmac_secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        return sha256, sig

    def _verify_bytes(self, payload: bytes, expected_sha: str, expected_hmac: str) -> bool:
        sha256, sig = self._sign_bytes(payload)
        return hmac.compare_digest(sha256, expected_sha) and hmac.compare_digest(sig, expected_hmac)

    def ensure_trained_model(self, force_retrain: bool = False) -> dict[str, Any]:
        settings.model_dir.mkdir(parents=True, exist_ok=True)
        model_path = settings.model_dir / "isolation_forest_v1.pkl"

        if model_path.exists() and not force_retrain:
            loaded = self.load_verified_model()
            if loaded:
                return loaded

        # Synthetic benign HTTP baseline distribution (human API + web usage)
        rng = np.random.default_rng(2026)
        n_samples = 450
        benign_x = np.column_stack(
            [
                rng.uniform(1.0, 9.0, n_samples),       # req_per_min
                rng.uniform(0.0, 0.12, n_samples),      # fail_ratio
                rng.integers(1, 5, n_samples),          # unique_paths
                rng.uniform(2.1, 3.7, n_samples),       # uri_entropy
                np.zeros(n_samples),                    # matched_rule_count
                rng.uniform(0.0, 0.18, n_samples),      # ua_automation_score
                rng.uniform(0.0, 0.05, n_samples),      # payload_obfuscation_score
                rng.integers(1, 4, n_samples),          # path_depth
            ]
        )

        clf = IsolationForest(
            n_estimators=120,
            contamination=0.06,
            random_state=42,
        )
        clf.fit(benign_x)

        raw_bytes = pickle.dumps(clf)
        model_path.write_bytes(raw_bytes)
        sha256, sig = self._sign_bytes(raw_bytes)
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        with get_conn() as conn:
            conn.execute("UPDATE model_registry SET active = 0")
            conn.execute(
                """
                INSERT OR REPLACE INTO model_registry (
                    model_id, name, version, algorithm, sha256, hmac_signature,
                    hmac_verified, active, trained_samples, contamination, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "mdl_isoforest_v010",
                    "isolation-forest-fallback",
                    "v0.1.0",
                    "IsolationForest(n_estimators=120)",
                    sha256,
                    sig,
                    1,
                    1,
                    n_samples,
                    0.06,
                    now_iso,
                ),
            )

        self.model = clf
        self.model_name = "isolation-forest-fallback v0.1.0"
        self.hmac_verified = True
        return {
            "model_id": "mdl_isoforest_v010",
            "name": "isolation-forest-fallback",
            "version": "v0.1.0",
            "sha256": sha256,
            "hmac_verified": True,
        }

    def load_verified_model(self) -> dict[str, Any] | None:
        model_path = settings.model_dir / "isolation_forest_v1.pkl"
        if not model_path.exists():
            return None

        with get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM model_registry WHERE active = 1 ORDER BY created_at DESC LIMIT 1"
            ).fetchone()

        if not row:
            return None

        raw_bytes = model_path.read_bytes()
        verified = self._verify_bytes(raw_bytes, row["sha256"], row["hmac_signature"])
        if not verified:
            self.model = None
            self.hmac_verified = False
            self.model_name = "isolation-forest-fallback v0.1.0"
            with get_conn() as conn:
                conn.execute(
                    "UPDATE model_registry SET hmac_verified = 0 WHERE model_id = ?",
                    (row["model_id"],),
                )
            return {
                "model_id": row["model_id"],
                "name": row["name"],
                "version": row["version"],
                "sha256": row["sha256"],
                "hmac_verified": False,
            }

        self.model = pickle.loads(raw_bytes)
        self.hmac_verified = True
        self.model_name = f"{row['name']} {row['version']}"
        return {
            "model_id": row["model_id"],
            "name": row["name"],
            "version": row["version"],
            "sha256": row["sha256"],
            "hmac_verified": True,
        }

    def _heuristic_score(self, features: dict[str, float]) -> float:
        # Normalized deterministic fallback aligned to [0.15 .. 0.95]
        vel = min(1.0, features["req_per_min"] / 35.0)
        fail = min(1.0, features["fail_ratio"])
        uniq = min(1.0, features["unique_paths"] / 15.0)
        ent = min(1.0, max(0.0, (features["uri_entropy"] - 2.6) / 2.2))
        rules = min(1.0, features["matched_rule_count"] / 3.0)
        ua = features["ua_automation_score"]
        obf = features["payload_obfuscation_score"]

        raw = (
            0.22 * vel
            + 0.24 * fail
            + 0.14 * uniq
            + 0.08 * ent
            + 0.18 * rules
            + 0.08 * ua
            + 0.06 * obf
        )
        # Keep benign baseline near ~0.32 - 0.58 and attacks ~0.64 - 0.94
        return round(min(0.98, max(0.12, 0.22 + raw * 0.76)), 4)

    def score(self, features: dict[str, float], active_policy: str = "baseline") -> PredictionResult:
        heuristic = self._heuristic_score(features)

        if self.model is not None:
            vec = _vectorize(features)
            # IsolationForest decision_function: negative = anomalous, positive = normal
            raw_df = float(self.model.decision_function(vec)[0])
            iso_score = 1.0 / (1.0 + math.exp(raw_df * 5.0))
            score = round(min(0.99, max(0.10, 0.45 * iso_score + 0.55 * heuristic)), 4)
        else:
            score = heuristic

        # Policy sensitivity tuning
        threshold = self.threshold
        if active_policy == "strict":
            threshold = 0.57
        elif active_policy == "lockdown":
            threshold = 0.52

        if score >= threshold or features["matched_rule_count"] >= 2:
            classification = "suspicious"
            if active_policy == "lockdown" and score >= 0.72:
                advisory_action = "block"
            else:
                advisory_action = "alert"
        else:
            classification = "benign"
            advisory_action = "allow"

        return PredictionResult(
            model_name=self.model_name,
            anomaly_score=score,
            classification=classification,
            advisory_action=advisory_action,
            hmac_verified=self.hmac_verified,
        )


anomaly_engine = AnomalyEngine()

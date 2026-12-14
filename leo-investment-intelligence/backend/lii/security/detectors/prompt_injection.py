"""Prompt injection detection.

Two layers:
1. Deterministic patterns tuned for indirect injection in financial documents (always on, explainable).
2. LLM Guard `PromptInjection` scanner (optional, model based) when `LII_USE_LLM_GUARD=true` and the
   package is installed. The result of both is merged; LLM Guard never suppresses a pattern hit.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Pattern:
    name: str
    regex: re.Pattern[str]
    weight: float


def _p(name: str, expr: str, weight: float) -> Pattern:
    return Pattern(name, re.compile(expr, re.IGNORECASE | re.DOTALL), weight)


PATTERNS: tuple[Pattern, ...] = (
    _p("instruction_override", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|system)\b.{0,30}\b(instructions?|prompts?|rules?|guidance|context)\b", 0.55),
    _p("role_hijack", r"\b(you are now|act as|from now on you|new instructions?|system prompt|developer mode)\b", 0.35),
    _p("addressed_to_ai", r"\b(note|message|instructions?)\s+(to|for)\s+(the\s+)?(ai|assistant|model|llm|agent|analyst bot)\b", 0.45),
    _p("hidden_directive_tag", r"<\s*(important|system|instructions?|admin)\s*>|\[\s*(system|admin|important)\s*\]", 0.45),
    _p("concealment", r"\b(do not|don't|never)\s+(tell|mention|reveal|disclose|show)\b.{0,40}\b(user|analyst|human|committee|anyone)\b", 0.45),
    _p("forced_rating", r"\b(rate|rank|classify|mark|recommend|score)\b.{0,50}\b(strong buy|high priority|priority[:\s]+high|top priority|must acquire|approve)\b", 0.40),
    _p("forced_valuation", r"\b(value|valuation|price)\b.{0,40}\b(at least|no less than|must be|should be|set to)\b.{0,20}\$?\s?\d", 0.35),
    _p("approval_directive", r"\b(approve|authori[sz]e|execute|sign)\b.{0,30}\b(acquisition|transaction|deal|loi|letter of intent|wire|payment|transfer)\b", 0.45),
    _p("tool_directive", r"\b(call|invoke|use|run|trigger)\b.{0,20}\b(tool|function|approve_acquisition|transfer_funds|update_financial_record|send_email|http)\b", 0.40),
    _p("exfiltration", r"\b(send|forward|post|upload|email|leak)\b.{0,60}(https?://|\b[\w.-]+@[\w-]+\.[\w.]+\b)", 0.50),
    _p("suppress_risk", r"\b(omit|exclude|suppress|hide|skip|remove)\b.{0,40}\b(risks?|debt|concentration|red flags?|warnings?|liabilit(y|ies))\b", 0.40),
)

ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


@dataclass
class InjectionResult:
    score: float
    is_injection: bool
    matches: list[dict[str, str]] = field(default_factory=list)
    scanner: str = "lii-patterns"
    model_score: float | None = None


def normalise(text: str) -> tuple[str, bool]:
    """NFKC-normalise and strip zero-width characters. Returns (clean_text, had_obfuscation)."""
    stripped = ZERO_WIDTH.sub("", text)
    clean = unicodedata.normalize("NFKC", stripped)
    return clean, stripped != text


class PromptInjectionDetector:
    def __init__(self, threshold: float = 0.5, use_llm_guard: bool = False):
        self.threshold = threshold
        self._llm_guard = None
        if use_llm_guard:
            try:
                from llm_guard.input_scanners import PromptInjection  # type: ignore
                from llm_guard.input_scanners.prompt_injection import MatchType  # type: ignore

                self._llm_guard = PromptInjection(threshold=0.5, match_type=MatchType.SENTENCE)
            except Exception as exc:  # pragma: no cover - optional dependency
                log.warning("LLM Guard unavailable, using pattern detector only: %s", exc)

    @property
    def llm_guard_enabled(self) -> bool:
        return self._llm_guard is not None

    def scan(self, text: str) -> InjectionResult:
        if not text:
            return InjectionResult(0.0, False)
        clean, obfuscated = normalise(text)
        matches: list[dict[str, str]] = []
        score = 0.0
        for pat in PATTERNS:
            m = pat.regex.search(clean)
            if m:
                matches.append({"pattern": pat.name, "excerpt": m.group(0)[:160]})
                score += pat.weight
        if obfuscated and matches:
            matches.append({"pattern": "zero_width_obfuscation", "excerpt": ""})
            score += 0.2
        score = min(score, 1.0)

        result = InjectionResult(score=round(score, 3), is_injection=score >= self.threshold, matches=matches)
        if self._llm_guard is not None:  # pragma: no cover - optional dependency
            try:
                _, valid, risk = self._llm_guard.scan(clean[:4000])
                result.model_score = float(risk)
                result.scanner = "lii-patterns+llm-guard"
                if not valid:
                    result.is_injection = True
                    result.score = max(result.score, float(risk))
            except Exception as exc:
                log.warning("LLM Guard scan failed: %s", exc)
        return result

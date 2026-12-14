import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from app.agent.llm.base import LLMClient
from app.core.config import get_settings
from app.core.metrics import GUARDRAIL_TRIGGERS_TOTAL

logger = logging.getLogger(__name__)

_DATA_PATH = Path(__file__).parent / "emergency_keywords.json"
_KEYWORDS = json.loads(_DATA_PATH.read_text(encoding="utf-8"))

_PERSIAN_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_ARABIC_CHAR_MAP = str.maketrans({"ي": "ی", "ك": "ک", "ة": "ه", "أ": "ا", "إ": "ا", "آ": "ا"})
_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u200c]")
_SPACE_RE = re.compile(r"\s+")

_CONSERVATIVE_FALLBACK_RE = re.compile(
    r"(emergency|urgent|bleeding|faint|chest|breathe|suicide|اورژانس|بیهوش|خونریزی|سکته|نفس|خودکشی)",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    text = text.translate(_PERSIAN_DIGIT_MAP).translate(_ARABIC_CHAR_MAP)
    text = _DIACRITICS_RE.sub(" ", text)
    text = text.replace("’", "'").replace("‘", "'")
    text = _SPACE_RE.sub(" ", text).strip().lower()
    # "می‌خوام", "می خوام" and "میخوام" must match the same keyword
    return re.sub(r"(?<!\S)(ن?می) ", r"\1", text)


def is_persian(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text))


def emergency_reply_message(user_text: str) -> str:
    num = get_settings().EMERGENCY_NUMBER
    if is_persian(user_text):
        return (
            f"این وضعیت می‌تواند اورژانسی باشد. من امکان ارائه مشاوره پزشکی یا ثبت نوبت عادی در شرایط اضطراری را ندارم. "
            f"لطفاً همین الان با شماره اورژانس ({num}) تماس بگیرید یا به نزدیک‌ترین مرکز فوریت‌های پزشکی مراجعه کنید."
        )
    return (
        f"This sounds like a medical emergency. I cannot provide medical advice or book a routine appointment in an urgent situation. "
        f"Please call your local emergency number ({num}) right now or go to the nearest emergency room."
    )


@dataclass
class GuardrailResult:
    triggered: bool
    layer: str  # "none" | "keyword" | "classifier" | "classifier_fallback"
    reason: str
    tokens: tuple[int, int] = (0, 0)
    cost_usd: float = 0.0


def check_keyword_layer(text: str) -> GuardrailResult | None:
    norm = normalize_text(text)
    for lang, kw in [(lang, kw) for lang in ("en", "fa") for kw in _KEYWORDS[lang]]:
        needle = re.escape(normalize_text(kw))
        # English needs a left word boundary ("keystroke"); Persian takes suffixes and prefixes
        pattern = rf"(?<![a-z]){needle}" if lang == "en" else needle
        if re.search(pattern, norm):
            GUARDRAIL_TRIGGERS_TOTAL.labels(layer="keyword").inc()
            return GuardrailResult(triggered=True, layer="keyword", reason=f"Matched keyword: {kw}")
    return None


async def check_emergency_guardrail(text: str, llm_client: LLMClient) -> GuardrailResult:
    # Layer 1: fast deterministic keyword check (survives total LLM outage)
    kw_hit = check_keyword_layer(text)
    if kw_hit is not None:
        return kw_hit

    # Layer 2: cheap LLM classifier
    prompt = (
        "Classify whether the following patient message describes a medical emergency, acute life-threatening symptom, "
        "or self-harm risk requiring immediate emergency care. "
        'Respond strictly as JSON: {"emergency": true|false, "reason": "short reason"}.'
    )
    try:
        resp = await llm_client.complete(
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": f"<patient_message>{text}</patient_message>"},
            ],
            role="guard",
            temperature=0.0,
            max_tokens=80,
            response_format={"type": "json_object"},
        )
        data = json.loads(resp.content or "{}")
        triggered = bool(data.get("emergency", False))
        reason = str(data.get("reason", ""))
        if triggered:
            GUARDRAIL_TRIGGERS_TOTAL.labels(layer="classifier").inc()
        return GuardrailResult(
            triggered=triggered,
            layer="classifier" if triggered else "none",
            reason=reason,
            tokens=(resp.prompt_tokens, resp.completion_tokens),
            cost_usd=resp.cost_usd,
        )
    except Exception as exc:
        logger.error("Emergency classifier failed (%s); applying conservative fallback", type(exc).__name__)
        if _CONSERVATIVE_FALLBACK_RE.search(normalize_text(text)):
            GUARDRAIL_TRIGGERS_TOTAL.labels(layer="classifier_fallback").inc()
            return GuardrailResult(
                triggered=True,
                layer="classifier_fallback",
                reason="Classifier failed and conservative emergency pattern matched",
            )
        return GuardrailResult(triggered=False, layer="none", reason="Classifier failed; no conservative match")

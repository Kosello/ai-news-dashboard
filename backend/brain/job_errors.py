"""Structured briefing-job failures and guarded LLM diagnosis.

System facts are persisted first; the optional LLM interpretation receives only
sanitized facts and never grants itself permission to mutate infrastructure.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from django.db.utils import OperationalError

from brain.client import BrainClient, BrainError

# These are safe only when explicitly selected by the existing retry workflow.
# They never change credentials, Compose, production, or execute arbitrary shell.
SAFE_AUTOMATIC_ACTIONS = frozenset({
    "retry_stage",
    "resume_chunks",
    "probe_routes",
    "cleanup_temporary_files",
    "jetson_then_wol_pc",
})

_SENSITIVE_KEY = re.compile(
    r"(?:^|[_\-.])(?:api[_\-.]?key|access[_\-.]?token|auth(?:orization)?|"
    r"bearer|token|secret|password|passwd|credential|cookie|private[_\-.]?key)(?:$|[_\-.])",
    re.IGNORECASE,
)
_QUERY_SECRET = re.compile(
    r"([?&](?:api[_-]?key|access[_-]?token|authorization|auth|bearer|token|secret|"
    r"password|passwd|credential|cookie|t)=)([^&#\s]+)",
    re.IGNORECASE,
)
_ASSIGNMENT_SECRET = re.compile(
    r"(\b(?:api[_-]?key|access[_-]?token|authorization|auth|bearer|token|secret|"
    r"password|passwd|credential|cookie)\b\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)",
    re.IGNORECASE,
)
_AUTH_HEADER = re.compile(r"\b(?:authorization|x-api-key)\s*:\s*[^\r\n]+", re.IGNORECASE)
_BEARER = re.compile(r"\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=:-]+", re.IGNORECASE)
_URL_CREDENTIALS = re.compile(r"(https?://)([^\s/@:]+):([^\s/@]+)@", re.IGNORECASE)
_SECRET_FILE = re.compile(r"(?:/run/secrets|~?/?[^\s'\"]*/\.ssh)/[^\s'\"]+", re.IGNORECASE)


@dataclass(frozen=True)
class JobFailure:
    code: str
    message: str
    stage: str
    retryable: bool
    available_actions: tuple[str, ...]
    details: dict[str, Any]


def classify_job_error(exc: Exception, stage: str = "") -> JobFailure:
    """Convert an exception to stable factual fields without LLM inference."""
    message = str(exc).strip() or exc.__class__.__name__
    lowered = message.lower()
    if "jetson" in lowered and ("timed out" in lowered or "timeout" in lowered):
        return JobFailure("JETSON_TIMEOUT", message, stage, True, ("resume_chunks", "jetson_then_wol_pc"), {})
    if "ssh" in lowered and ("permission denied" in lowered or "authentication" in lowered):
        return JobFailure("SSH_AUTH_FAILED", message, stage, False, ("probe_routes",), {})
    if "wake" in lowered or "wol" in lowered:
        return JobFailure("WOL_FAILED", message, stage, True, ("probe_routes", "retry_stage"), {})
    if isinstance(exc, BrainError) or "hermes-brain" in lowered or "all brain routes unavailable" in lowered:
        # The brain bridge exhausted every provider route (hermes-codex,
        # ollama-cloud, openrouter) or could not be reached. This is an
        # upstream availability problem, not a content defect: park the job
        # in the retry queue instead of failing it permanently.
        if "429" in lowered or "rate limited" in lowered:
            return JobFailure("BRAIN_RATE_LIMITED", message, stage, True, ("retry_stage",), {})
        return JobFailure("BRAIN_UNAVAILABLE", message, stage, True, ("retry_stage",), {})
    if "moderation dispatch failed" in lowered:
        return JobFailure("MODERATION_DISPATCH_FAILED", message, stage, True, ("retry_stage",), {})
    if "moderation timed out" in lowered:
        return JobFailure("MODERATION_TIMEOUT", message, stage, True, ("retry_stage",), {})
    if "story publication failed" in lowered:
        return JobFailure("STORY_PUBLICATION_FAILED", message, stage, True, ("retry_stage",), {})
    if "json" in lowered:
        return JobFailure("LLM_INVALID_JSON", message, stage, True, ("retry_stage",), {})
    if isinstance(exc, TimeoutError) or "timed out" in lowered or "timeout" in lowered:
        return JobFailure("OPERATION_TIMEOUT", message, stage, True, ("retry_stage",), {})
    if "no fresh stories" in lowered:
        return JobFailure("NO_FRESH_STORIES", message, stage, True, ("retry_stage",), {})
    if "wav" in lowered or "audio" in lowered:
        return JobFailure("WAV_INVALID", message, stage, True, ("resume_chunks",), {})
    if isinstance(exc, OperationalError) or "database is locked" in lowered:
        # SQLite contention is transient by nature (short transactions, 20 s
        # timeout elsewhere); parking the job back in the retry queue is the
        # correct recovery, never a permanent failure.
        return JobFailure("DATABASE_LOCKED", message, stage, True, ("retry_stage",), {})
    return JobFailure("GENERATION_FAILED", message, stage, False, (), {})


def _is_sensitive_key(key: str) -> bool:
    normalized = str(key).strip().replace(" ", "_")
    return bool(_SENSITIVE_KEY.search(normalized))


def _sanitize_string(value: str) -> str:
    """Remove recognizable secret-bearing values from free-form exceptions."""
    value = _QUERY_SECRET.sub(r"\1[REDACTED]", value)
    value = _ASSIGNMENT_SECRET.sub(r"\1[REDACTED]", value)
    value = _AUTH_HEADER.sub("Authorization: [REDACTED]", value)
    value = _BEARER.sub("Bearer [REDACTED]", value)
    value = _URL_CREDENTIALS.sub(r"\1[REDACTED]:[REDACTED]@", value)
    return _SECRET_FILE.sub("[REDACTED]", value)


def sanitize_error_details(value: Any, key: str = "") -> Any:
    """Recursively redact credentials before persistence or LLM analysis."""
    if _is_sensitive_key(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): sanitize_error_details(item_value, str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_error_details(item) for item in value]
    if isinstance(value, str):
        return _sanitize_string(value)
    return value


DIAGNOSIS_SYSTEM = (
    "You diagnose a failed background briefing job from supplied system facts. "
    "Do not invent evidence. Respond only with one valid JSON object."
)


def diagnose_job_error(job, brain=None) -> dict[str, Any]:
    """Persist a bounded AI interpretation while preserving factual job fields."""
    brain = brain or BrainClient()
    facts = {
        "error_code": job.error_code,
        "error_message": sanitize_error_details(job.error_message),
        "stage": job.stage,
        "requested_minutes": job.requested_minutes,
        "route": job.route,
        "retryable": job.retryable,
        "retry_count": job.retry_count,
        "progress": [job.progress_current, job.progress_total],
        "details": sanitize_error_details(job.error_details),
    }
    prompt = (
        "Explain this failure in plain language and propose the safest next step. "
        "Return keys: explanation, likely_cause, evidence_used, solution_steps, "
        "can_self_heal, proposed_action, question_for_user, confidence. "
        f"System facts: {json.dumps(facts, sort_keys=True)}"
    )
    response = brain.chat_json(
        DIAGNOSIS_SYSTEM,
        prompt,
        max_tokens=900,
        stage="briefing_error",
        reasoning_effort="medium",
    )
    allowed_keys = {
        "explanation", "likely_cause", "evidence_used", "solution_steps",
        "can_self_heal", "proposed_action", "question_for_user", "confidence",
    }
    diagnosis = {
        key: sanitize_error_details(value, key)
        for key, value in response.items()
        if key in allowed_keys
    }
    proposed = str(diagnosis.get("proposed_action") or "")
    diagnosis["automatic_action_allowed"] = proposed in SAFE_AUTOMATIC_ACTIONS
    job.llm_diagnosis = diagnosis
    job.llm_diagnosis_text = str(diagnosis.get("explanation") or "")
    job.save(update_fields=["llm_diagnosis", "llm_diagnosis_text"])
    return diagnosis

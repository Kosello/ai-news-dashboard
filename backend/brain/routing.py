"""Safe, database-backed model routing for the curation brain.

Only provider/model metadata is stored here. Provider credentials and endpoint
selection remain on the Pi bridge and are never returned to the browser.
"""

from __future__ import annotations

import json
import re
from typing import Any

from django.db import transaction
from django.db.utils import OperationalError, ProgrammingError
from django.utils.text import slugify

from brain.models import CurationRouteOption, Setting
from brain.provider_catalog import ProviderCatalogError, catalog_model_ids, get_provider_catalog

MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
MAX_FALLBACKS = 8
REASONING_LEVELS = tuple(value for value, _label in CurationRouteOption.Reasoning.choices)

DEFAULT_ROUTE_OPTIONS = (
    {
        "key": "hermes-codex-luna",
        "label": "Hermes / Codex Luna",
        "provider": CurationRouteOption.Provider.HERMES_CODEX,
        "model": "gpt-5.6-luna",
        "reasoning": CurationRouteOption.Reasoning.MAX,
    },
    {
        "key": "ollama-deepseek-flash",
        "label": "Ollama Cloud DeepSeek Flash",
        "provider": CurationRouteOption.Provider.OLLAMA_CLOUD,
        "model": "deepseek-v4-flash:0731",
        "reasoning": CurationRouteOption.Reasoning.MAX,
    },
    {
        "key": "ollama-local-qwen",
        "label": "PC Ollama Qwen3.8 27B",
        "provider": CurationRouteOption.Provider.OLLAMA_LOCAL,
        "model": "qwen3.8:latest",
        "reasoning": CurationRouteOption.Reasoning.MAX,
    },
)
DEFAULT_PRIMARY = DEFAULT_ROUTE_OPTIONS[0]["key"]
DEFAULT_FALLBACKS = [item["key"] for item in DEFAULT_ROUTE_OPTIONS[1:]]


def validate_model_id(value: Any) -> str:
    """Validate an opaque provider model ID without allowing shell syntax."""
    model = str(value or "").strip()
    if not MODEL_ID_RE.fullmatch(model):
        raise ValueError(
            "model must contain 1-128 letters, numbers, dots, colons, slashes, "
            "or hyphens"
        )
    return model


def validate_route_model(provider: Any, value: Any) -> str:
    """Validate a model ID; cloud routes must come from the fetched catalog."""
    model = validate_model_id(value)
    if str(provider or '').strip() == CurationRouteOption.Provider.OLLAMA_LOCAL:
        return model
    try:
        catalog = get_provider_catalog()
    except ProviderCatalogError as exc:
        raise ValueError(str(exc)) from exc
    if model not in catalog_model_ids(catalog, str(provider or '').strip()):
        raise ValueError('cloud provider models must be selected from the fetched catalog')
    return model


def validate_reasoning_level(value: Any) -> str:
    """Validate the provider route's requested reasoning level."""
    reasoning = str(value or CurationRouteOption.Reasoning.MAX).strip().lower()
    if reasoning not in REASONING_LEVELS:
        raise ValueError(f'reasoning must be one of: {", ".join(REASONING_LEVELS)}')
    return reasoning


def make_route_key(label: str, model: str) -> str:
    """Create a stable slug for a newly added route option."""
    key = slugify(label) or slugify(model.replace(":", "-"))
    return key[:64] or "curation-route"


def option_payload(option: CurationRouteOption | dict[str, Any]) -> dict[str, Any]:
    """Serialize only non-secret route metadata."""
    if isinstance(option, dict):
        return {
            "key": option["key"],
            "label": option["label"],
            "provider": option["provider"],
            "provider_label": dict(CurationRouteOption.Provider.choices).get(option["provider"], option["provider"]),
            "model": option["model"],
            "reasoning": option.get("reasoning", CurationRouteOption.Reasoning.MAX),
            "enabled": option.get("enabled", True),
            "built_in": option.get("built_in", True),
        }
    return {
        "key": option.key,
        "label": option.label,
        "provider": option.provider,
        "provider_label": option.get_provider_display(),
        "model": option.model,
        "reasoning": option.reasoning,
        "enabled": option.enabled,
        "built_in": option.built_in,
    }


def _all_options() -> list[CurationRouteOption | dict[str, Any]]:
    """Read catalog rows, with a pre-migration fallback for safe startup."""
    try:
        rows = list(CurationRouteOption.objects.all())
    except (OperationalError, ProgrammingError):
        return list(DEFAULT_ROUTE_OPTIONS)
    return rows or list(DEFAULT_ROUTE_OPTIONS)


def _setting_fallbacks() -> list[str]:
    raw = Setting.get("curation_fallback_routes", "")
    if not raw:
        return list(DEFAULT_FALLBACKS)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        value = [part.strip() for part in raw.split(",")]
    if not isinstance(value, list):
        return list(DEFAULT_FALLBACKS)
    return [str(item) for item in value if str(item)]


def _option_map() -> dict[str, CurationRouteOption | dict[str, Any]]:
    return {str(item["key"] if isinstance(item, dict) else item.key): item for item in _all_options()}


def _is_enabled(option: CurationRouteOption | dict[str, Any]) -> bool:
    return option.get("enabled", True) if isinstance(option, dict) else option.enabled


def _enabled_option(options: dict[str, CurationRouteOption | dict[str, Any]], key: str):
    option = options.get(key)
    if option is None:
        return None
    return option if _is_enabled(option) else None


def get_curation_plan() -> dict[str, Any]:
    """Return the active primary/fallback route plan for one brain client."""
    options = _option_map()
    primary_key = Setting.get("curation_primary_route", DEFAULT_PRIMARY)
    primary = _enabled_option(options, primary_key) or _enabled_option(options, DEFAULT_PRIMARY)
    if primary is None:
        primary = next(
            (item for item in options.values() if _is_enabled(item)),
            None,
        )
    if primary is None:
        # This is only reachable if the database is empty and a migration fallback
        # was unexpectedly unavailable; keep the client usable with the old default.
        primary = DEFAULT_ROUTE_OPTIONS[0]

    primary_key = primary["key"] if isinstance(primary, dict) else primary.key
    fallback_items = []
    seen = {primary_key}
    for key in _setting_fallbacks()[:MAX_FALLBACKS]:
        if key in seen:
            continue
        option = _enabled_option(options, key)
        if option is not None:
            fallback_items.append(option)
            seen.add(key)

    return {
        "primary": option_payload(primary),
        "fallbacks": [option_payload(item) for item in fallback_items],
    }


def get_curation_settings() -> dict[str, Any]:
    """Return the catalog and active selection for the settings UI."""
    options = [option_payload(item) for item in _all_options()]
    plan = get_curation_plan()
    return {
        "primary": plan["primary"],
        "fallbacks": plan["fallbacks"],
        "options": options,
        "available_providers": [
            {"value": value, "label": label}
            for value, label in CurationRouteOption.Provider.choices
        ],
    }


def route_plan_request_payload() -> dict[str, Any]:
    """Build the bridge field without sending labels, credentials, or URLs."""
    plan = get_curation_plan()
    return {
        "primary": {
            "key": plan["primary"]["key"],
            "provider": plan["primary"]["provider"],
            "model": plan["primary"]["model"],
            "reasoning": plan["primary"]["reasoning"],
        },
        "fallbacks": [
            {
                "key": item["key"],
                "provider": item["provider"],
                "model": item["model"],
                "reasoning": item["reasoning"],
            }
            for item in plan["fallbacks"]
        ],
    }


def save_curation_selection(primary_key: Any, fallback_keys: Any) -> dict[str, Any]:
    """Validate and atomically save the active route selection."""
    primary_key = str(primary_key or "")
    if not isinstance(fallback_keys, list):
        raise ValueError("fallbacks must be a list of route keys")
    fallback_keys = [str(key) for key in fallback_keys]
    if len(fallback_keys) > MAX_FALLBACKS:
        raise ValueError(f"at most {MAX_FALLBACKS} fallbacks are allowed")
    if len(set(fallback_keys)) != len(fallback_keys):
        raise ValueError("fallbacks must not contain duplicates")

    options = _option_map()
    primary = _enabled_option(options, primary_key)
    if primary is None:
        raise ValueError("primary must name an enabled curation option")
    if primary_key in fallback_keys:
        raise ValueError("primary cannot also be a fallback")
    for key in fallback_keys:
        if _enabled_option(options, key) is None:
            raise ValueError(f"fallback is not an enabled curation option: {key}")

    with transaction.atomic():
        Setting.set("curation_primary_route", primary_key)
        Setting.set("curation_fallback_routes", json.dumps(fallback_keys, separators=(",", ":")))
    return get_curation_settings()

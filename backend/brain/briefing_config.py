"""Feature boundary for the development-only durable briefing system.

The production dashboard must not accidentally gain a queue worker merely because
source files are shared or copied.  The feature is therefore opt-in through a
Django setting or environment variable, and the development Compose project sets
it explicitly.
"""

from __future__ import annotations

import os

from django.conf import settings

_TRUE = {"1", "true", "yes", "on"}


def briefing_jobs_enabled() -> bool:
    """Return whether durable briefing APIs/workers are explicitly enabled."""
    configured = getattr(settings, "BRIEFING_JOBS_ENABLED", None)
    if configured is None:
        configured = os.environ.get("BRIEFING_JOBS_ENABLED", "0")
    if isinstance(configured, bool):
        return configured
    return str(configured).strip().lower() in _TRUE

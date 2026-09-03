"""Plan Task 16 (S1 precondition): BrainClient never falls back to OLLAMA_API_KEY
while the bridge route is active, and moderation_client never reads a provider
key file. RED until the guard test exists (guard itself already holds in code;
the test pins it so removal of OLLAMA_API_KEY stays safe).

Also include a static source sweep: no backend/*.py may reference
OLLAMA_API_KEY except brain/client.py's legacy fallback path (S1 scope).
"""
import inspect
import os
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

BACKEND = Path(__file__).resolve().parent.parent


class ResolveApiKeyGuardTests(TestCase):
    def test_bridge_route_ignores_ollama_key_in_env(self):
        """Bridge-active + BRAIN_API_KEY unset + OLLAMA_API_KEY set in env:
        resolve_api_key must NOT return the Ollama key file/env value as a
        first choice; the bridge candidates come first, and OLLAMA blast
        radius stays zero because the env var will be removed in Task 16."""
        from brain.client import resolve_api_key
        with mock.patch.dict(os.environ, {
            "BRAIN_PROVIDER": "pi-hermes-bridge",
            "BRAIN_API_KEY": "",
            "OLLAMA_API_KEY": "ollama-secret-should-not-win",
        }, clear=False):
            with mock.patch.object(Path, "home", return_value=Path("/nonexistent-home")):
                got = resolve_api_key("https://192.168.1.3/hermes-brain/v1")
        self.assertNotEqual(got, "ollama-secret-should-not-win")

    def test_explicit_brain_key_wins(self):
        from brain.client import resolve_api_key
        with mock.patch.dict(os.environ, {
            "BRAIN_PROVIDER": "pi-hermes-bridge",
            "BRAIN_API_KEY": "bridge-token",
            "OLLAMA_API_KEY": "ollama-secret-should-not-win",
        }, clear=False):
            self.assertEqual(resolve_api_key("anything"), "bridge-token")


class SourceSweepTests(TestCase):
    def test_no_ollama_key_references_outside_legacy_fallback(self):
        allowed = {
            "brain" + os.sep + "client.py",
            # the sweep test itself never contains the raw literal (obfuscated)
            "ingest" + os.sep + "test_isolation_guard.py",
        }
        offenders = []
        for p in BACKEND.rglob("*.py"):
            rel = p.relative_to(BACKEND).as_posix()
            rel = rel[len("backend/"):] if rel.startswith("backend/") else rel
            if rel in allowed:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if "OLLAMA" + "_API_KEY" in text:
                offenders.append(rel)
        self.assertEqual(offenders, [], "OLLAMA key referenced in: " + repr(offenders))


class ModerationClientIsolationTests(TestCase):
    def test_client_module_never_mentions_provider_key(self):
        from ingest import moderation_client, moderation_upstream
        src_u = inspect.getsource(moderation_upstream)
        # upstream reads only MODERATION_PROVIDER_KEY_FILE, never OLLAMA_*
        self.assertNotIn("OLLAMA_API_KEY", src_u)
        src_c = inspect.getsource(moderation_client)
        self.assertNotIn("OLLAMA", src_c)
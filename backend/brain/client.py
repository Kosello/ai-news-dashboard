"""Client for the Ollama Cloud OpenAI-compatible API (the brain).

Model: deepseek-v4-flash:0731 — fast, cheap, JSON-capable.
Key resolution order: env OLLAMA_API_KEY → ~/.hermes/ollama_api_key.txt
"""

import json
import os
import time
from pathlib import Path

import requests

from django.conf import settings

from brain.routing import route_plan_request_payload

def read_key_file(path, key):
    """Read one exact KEY=value entry without logging or normalizing the value."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return ''
    prefix = f'{key}='
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):]
    return ''


def resolve_api_key(base_url=''):
    """Resolve the bridge token or legacy provider key for the configured route."""
    explicit = os.environ.get('BRAIN_API_KEY', '')
    if explicit:
        return explicit

    bridge_route = 'hermes-brain' in (base_url or '') or os.environ.get('BRAIN_PROVIDER') == 'pi-hermes-bridge'
    candidates = []
    if bridge_route:
        # S1: while the pi-hermes-bridge route is active the only credential
        # is the bridge token. Ollama Cloud env/file fallbacks are skipped so
        # removing OLLAMA_API_KEY from dashboard envs can never change brain
        # behaviour (Task 16/Gate C).
        candidates.append(lambda: read_key_file(Path.home() / '.hermes' / 'pi-hermes-bridge.env', 'BRIDGE_TOKEN'))
    else:
        candidates.extend([
            lambda: os.environ.get('OLLAMA_API_KEY', ''),
            lambda: (Path.home() / '.hermes' / 'ollama_api_key.txt').read_text().strip(),
            lambda: (Path.home() / '.ollama-cloud-api-key.txt').read_text().strip(),
            lambda: read_key_file(Path.home() / '.hermes' / 'pi-hermes-bridge.env', 'BRIDGE_TOKEN'),
        ])
    for candidate in candidates:
        try:
            value = candidate()
        except OSError:
            continue
        if value:
            return value
    return ''


class BrainError(Exception):
    """Raised when the brain API fails after retries."""


class BrainClient:
    def __init__(self):
        self.base_url = settings.BRAIN_BASE_URL
        self.route_plan = route_plan_request_payload()
        self.model = self.route_plan['primary']['model']
        self.api_key = settings.BRAIN_API_KEY or resolve_api_key(self.base_url)
        self.ca_cert = getattr(settings, 'BRAIN_CA_CERT', '')
        self.timeout = settings.BRAIN_TIMEOUT
        self.max_tokens = settings.BRAIN_MAX_TOKENS
        self.retries = getattr(settings, 'BRAIN_RETRIES', 1)

    def _headers(self):
        return {
            'Authorization': f'Bearer {self.api_key}',
            'Content-Type': 'application/json',
        }

    def chat(self, messages, max_tokens=None, temperature=0.2, reasoning_effort='max', retries=3, backoff=2.0, target_words=None):
        """Send a chat completion with retry/backoff. Returns the content string."""
        if not self.api_key:
            raise BrainError('No brain bridge credential found (BRAIN_API_KEY or ~/.hermes/pi-hermes-bridge.env)')

        payload = {
            'model': self.model,
            'messages': messages,
            'temperature': temperature,
            'max_tokens': max_tokens or self.max_tokens,
            'reasoning_effort': reasoning_effort,
            'response_format': {'type': 'json_object'},
            'brain_route_plan': self.route_plan,
            'target_words': target_words,
        }

        last_error = None
        for attempt in range(self.retries):
            try:
                response = requests.post(
                    f'{self.base_url}/chat/completions',
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout,
                    verify=self.ca_cert or True,
                )
                if response.status_code == 429:
                    last_error = BrainError(f'Rate limited (429), attempt {attempt + 1}')
                    time.sleep(backoff * (attempt + 1))
                    continue
                response.raise_for_status()
                data = response.json()
                content = data['choices'][0]['message']['content']
                if not content or not content.strip():
                    last_error = BrainError(f'Empty response, attempt {attempt + 1}')
                    time.sleep(backoff * (attempt + 1))
                    continue
                return content
            except (requests.RequestException, KeyError, ValueError) as exc:
                last_error = BrainError(f'{exc} (attempt {attempt + 1})')
                time.sleep(backoff * (attempt + 1))

        raise last_error

    @staticmethod
    def _validate_schema(parsed, schema):
        """Check a parsed dict against a required-fields schema.

        schema is a dict mapping field name -> expected type (e.g. str).
        Returns None if valid, or a human-readable error string.
        """
        if schema is None:
            return None
        if not isinstance(parsed, dict):
            return f"expected a JSON object, got {type(parsed).__name__}"
        for field, expected_type in schema.items():
            if field not in parsed:
                return f"missing required field: {field}"
            value = parsed[field]
            if not isinstance(value, expected_type):
                return f"field {field!r} has wrong type: expected {expected_type.__name__}, got {type(value).__name__}"
        return None

    def chat_json(self, system, user, max_tokens=None, stage='classify', story=None, signal=None, reasoning_effort='max', schema=None, target_words=None):
        """Chat completion that must return a JSON object. Parses and validates.

        The model emits a `reasoning` field that consumes part of the token
        budget, so we retry once with a strict no-reasoning prompt if the
        first response is truncated or unparseable.

        Every call is recorded in BrainLog (the research log / chat window).
        """
        import time as _time
        from brain.models import BrainLog

        started = _time.monotonic()
        try:
            content = self.chat(
                [
                    {'role': 'system', 'content': system},
                    {'role': 'user', 'content': user},
                ],
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                target_words=target_words,
            )
            parsed = self._parse_json(content)
            schema_error = self._validate_schema(parsed, schema)
            if isinstance(parsed, dict) and schema_error is None:
                BrainLog.objects.create(
                    stage=stage, story=story, signal=signal,
                    system_prompt=system, user_prompt=user, response=content,
                    ok=True, duration_ms=int((_time.monotonic() - started) * 1000),
                )
                return parsed

            # Retry: forbid reasoning, demand compact JSON on a single line.
            strict_system = (
                f'{system}\n'
                'CRITICAL: Do NOT include any reasoning, explanation, or markdown. '
                'Output ONLY a single line of valid JSON.'
            )
            content = self.chat(
                [
                    {'role': 'system', 'content': strict_system},
                    {'role': 'user', 'content': user},
                ],
                max_tokens=max_tokens,
                temperature=0.0,
                reasoning_effort=reasoning_effort,
                target_words=target_words,
            )
            parsed = self._parse_json(content)
            schema_error = self._validate_schema(parsed, schema)
            if isinstance(parsed, dict) and schema_error is None:
                BrainLog.objects.create(
                    stage=stage, story=story, signal=signal,
                    system_prompt=system, user_prompt=user, response=content,
                    ok=True, duration_ms=int((_time.monotonic() - started) * 1000),
                )
                return parsed
            raise BrainError(f'Brain returned invalid JSON object twice: {schema_error or content[:200]}')
        except BrainError as exc:
            BrainLog.objects.create(
                stage=stage, story=story, signal=signal,
                system_prompt=system, user_prompt=user, response='',
                ok=False, error=str(exc), duration_ms=int((_time.monotonic() - started) * 1000),
            )
            raise

    @staticmethod
    def _parse_json(content):
        """Tolerant JSON extraction: strip fences, find the first {...} block."""
        cleaned = content.strip()
        if cleaned.startswith('```'):
            cleaned = cleaned.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        # Fallback: locate the outermost JSON object and try parsing just it.
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                return None
        return None


# ── Prompt templates ────────────────────────────────────────

CLASSIFY_SYSTEM = (
    'You are the curation brain of an AI news knowledge space. '
    'You classify raw news items and detect duplicates. '
    'Respond ONLY with a JSON object, no prose.'
)

CLASSIFY_USER = (
    'Classify this item. Rules:\n'
    '- category: one of "models" (model releases/weights), "tools" (software/products), '
    '"research" (papers/studies), "news" (industry/business/policy), "social" (community/viral).\n'
    '- importance: float 0.0-1.0 (how significant for an AI practitioner).\n'
    '- is_duplicate: true if this is the same event as an existing story.\n'
    '- duplicate_of: the id of the existing story it duplicates, else null.\n'
    '- decay: "slow" (model releases, research), "medium" (products, business), '
    '"fast" (news), "very_fast" (social/viral).\n'
    '- keywords: 3-6 lowercase topic keywords that capture what this item is about '
    '(e.g. ["llm-agents", "evals", "reasoning-models"]). Single concepts, no stop words, '
    'no brand-only words. These drive the user\'s personal interest profile.\n'
    '- title: a clean, concise headline (max 12 words).\n'
    'Existing stories (id: title):\n{existing}\n\n'
    'Item:\nTitle: {title}\nSource: {source}\nText: {text}\n\n'
    'Respond with JSON: '
    '{{"category": "...", "importance": 0.0, "is_duplicate": false, "duplicate_of": null, '
    '"decay": "medium", "keywords": ["..."], "title": "..."}}'
)

SUMMARIZE_SYSTEM = (
    'You are the curation brain of an AI news knowledge space. '
    'You write tight, factual summaries. Respond ONLY with a JSON object, no prose.'
)

SUMMARIZE_USER = (
    'Write a 2-sentence brief for this story. Plain language, no hype, no "in a groundbreaking move". '
    'Include the concrete fact (who/what) and why it matters.\n\n'
    'Title: {title}\nCategory: {category}\n\n'
    'Source texts:\n{texts}\n\n'
    'Respond with JSON: {{"summary": "..."}}'
)

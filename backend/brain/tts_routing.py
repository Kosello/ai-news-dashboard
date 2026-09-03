"""Pluggable TTS provider routing for Signal Desk voice summaries.

Providers are stored in the TTSProvider table (non-secret metadata only).
A primary provider plus an ordered fallback list is selected like curation
routing. Dispatch happens by provider kind:

- local_ssh: run a remote command over SSH (Kokoro, Ella on PC/Jetson)
- http: POST to an ElevenLabs-style TTS endpoint

API keys are never stored in the DB; they are read from server-side env
variables named by `key_env`.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import urllib.request
from pathlib import Path

from brain.models import Setting, TTSProvider
from brain.tts import (
    JETSON_FALLBACK_MODEL,
    JETSON_SSH_KNOWN_HOSTS,
    JETSON_SSH_KEY,
    JETSON_USER,
    JETSON_HOST,
    PC_PROFILES,
    PC_SSH_KNOWN_HOSTS,
    PC_SSH_KEY,
    PC_USER,
    PC_HOST,
    pc_is_available,
    TTSUnavailableError,
    _generate_jetson_speech,
    _generate_pc_profile_speech,
    _jetson_ssh_command,
    _pc_ssh_command,
    _run_bounded_process,
    _validate_wav,
)

DEFAULT_PRIMARY = 'kokoro'
DEFAULT_FALLBACKS = ['ella-pc', 'ella-jetson']

# Built-in provider definitions (seeded by data migration). These map to the
# existing Ella runtime paths so the proven PC/Jetson engines keep working.
BUILTIN_PROVIDERS = (
    {
        'key': 'kokoro',
        'label': 'Kokoro (PC)',
        'kind': TTSProvider.Kind.LOCAL_SSH,
        'host': PC_HOST,
        'user': PC_USER,
        'ssh_key_path': PC_SSH_KEY,
        'known_hosts': PC_SSH_KNOWN_HOSTS,
        'model_name': 'kokoro',
        'voice': 'af_heart',
        'remote_command': '/home/kosello/.venvs/kokoro-venv/bin/kokoro -m {voice} -o {output} -t {text}',
        'built_in': True,
    },
    {
        'key': 'ella-pc',
        'label': 'Ella 1.7B (PC)',
        'kind': TTSProvider.Kind.LOCAL_SSH,
        'host': PC_HOST,
        'user': PC_USER,
        'ssh_key_path': PC_SSH_KEY,
        'known_hosts': PC_SSH_KNOWN_HOSTS,
        'model_name': 'ella-v1-17b',
        'voice': 'ella',
        'remote_command': '',
        'built_in': True,
    },
    {
        'key': 'ella-jetson',
        'label': 'Ella 0.6B (Jetson)',
        'kind': TTSProvider.Kind.LOCAL_SSH,
        'host': JETSON_HOST,
        'user': JETSON_USER,
        'ssh_key_path': JETSON_SSH_KEY,
        'known_hosts': JETSON_SSH_KNOWN_HOSTS,
        'model_name': 'ella-v1-06b',
        'voice': 'ella',
        'remote_command': '',
        'built_in': True,
    },
)


def _all_providers() -> list[TTSProvider]:
    """Read provider rows, with a pre-migration fallback for safe startup."""
    try:
        return list(TTSProvider.objects.all())
    except Exception:  # noqa: BLE001 - pre-migration startup
        return []


def _provider_map() -> dict[str, TTSProvider]:
    return {p.key: p for p in _all_providers()}


def _run_scan_ssh(host: str, command: str, timeout: int = 8) -> str:
    """Run a read-only discovery command over SSH; return stdout or raise."""
    if host == 'pc':
        cmd = _pc_ssh_command(command)
    elif host == 'jetson':
        cmd = _jetson_ssh_command(command)
    else:
        raise OSError(f'unknown scan host: {host}')
    try:
        proc = _run_bounded_process(cmd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise OSError(f'scan timeout on {host}') from exc
    if proc.returncode != 0:
        raise OSError(f'scan failed on {host} (exit {proc.returncode})')
    return (proc.stdout or '').strip()


# Kokoro voice catalog (stable, shipped with the model). The CLI accepts any
# of these voice ids via -m.
KOKORO_VOICES = [
    {'id': 'af_heart', 'name': 'Heart', 'language': 'en'},
    {'id': 'af_nicole', 'name': 'Nicole', 'language': 'en'},
    {'id': 'am_michael', 'name': 'Michael', 'language': 'en'},
    {'id': 'af_river', 'name': 'River', 'language': 'en'},
    {'id': 'bm_lewis', 'name': 'Lewis', 'language': 'en'},
    {'id': 'af_bella', 'name': 'Bella', 'language': 'en'},
    {'id': 'am_adam', 'name': 'Adam', 'language': 'en'},
    {'id': 'af_sarah', 'name': 'Sarah', 'language': 'en'},
    {'id': 'am_george', 'name': 'George', 'language': 'en'},
    {'id': 'bf_emma', 'name': 'Emma', 'language': 'en'},
]


def _scan_pc() -> dict[str, object]:
    """Discover TTS engines/voices on the PC (Kokoro CLI + Qwen LoRA voices)."""
    engines = []
    # Kokoro CLI present?
    try:
        kokoro_bin = _run_scan_ssh('pc', 'command -v /home/kosello/.venvs/kokoro-venv/bin/kokoro || command -v kokoro')
    except OSError:
        kokoro_bin = ''
    if kokoro_bin:
        engines.append({
            'key': 'kokoro',
            'label': 'Kokoro',
            'kind': 'local_ssh',
            'host': 'pc',
            'model_name': 'kokoro',
            'voice': 'af_heart',
            'voices': KOKORO_VOICES,
            'remote_command': '/home/kosello/.venvs/kokoro-venv/bin/kokoro -m {voice} -o {output} -t {text}',
        })
    # Qwen LoRA adapter dirs -> custom voices
    try:
        lora_dirs = _run_scan_ssh('pc', 'ls -d /home/kosello/*-ella-lora /home/kosello/*-kate-lora 2>/dev/null')
    except OSError:
        lora_dirs = ''
    for line in lora_dirs.splitlines():
        line = line.strip()
        if not line:
            continue
        name = line.rstrip('/').split('/')[-1]
        # e.g. qwen-ella-lora -> qwen-ella, higgs-kate-lora -> higgs-kate
        stem = name.replace('-lora', '')
        engines.append({
            'key': stem,
            'label': f'Qwen {stem}',
            'kind': 'local_ssh',
            'host': 'pc',
            'model_name': 'ella-v1-17b',
            'voice': 'ella',
            'voices': [{'id': 'ella', 'name': stem, 'language': 'en'}],
            'adapter_dir': line,
        })
    return {'reachable': True, 'engines': engines}


def _scan_jetson() -> dict[str, object]:
    """Discover TTS engines on the Jetson (Ella harness)."""
    engines = []
    try:
        harness = _run_scan_ssh('jetson', 'ls /home/kosello/tts-test/jetson_gen.py 2>/dev/null')
    except OSError:
        harness = ''
    if harness:
        engines.append({
            'key': 'ella-jetson',
            'label': 'Ella 0.6B (Jetson)',
            'kind': 'local_ssh',
            'host': 'jetson',
            'model_name': 'ella-v1-06b',
            'voice': 'ella',
            'voices': [{'id': 'ella', 'name': 'Ella', 'language': 'en'}],
        })
    return {'reachable': True, 'engines': engines}


def _host_reachable(host: str) -> bool:
    """Probe whether a scan host is reachable over SSH right now."""
    try:
        _run_scan_ssh(host, 'true')
        return True
    except OSError:
        return False


def scan_local_tts() -> dict[str, object]:
    """Probe known hosts for local TTS engines and their voices.

    Returns a non-secret catalog of discoverable engines grouped by host,
    plus per-host reachability. Used by the settings UI to auto-populate
    the provider catalog instead of manual entry.
    """
    hosts = {}
    for host, scanner in (('pc', _scan_pc), ('jetson', _scan_jetson)):
        reachable = _host_reachable(host)
        if not reachable:
            hosts[host] = {'reachable': False, 'error': 'host unreachable', 'engines': []}
            continue
        try:
            hosts[host] = scanner()
            hosts[host]['reachable'] = True
        except OSError as exc:
            hosts[host] = {'reachable': False, 'error': str(exc), 'engines': []}
    engines = []
    for host in ('pc', 'jetson'):
        engines.extend(hosts[host].get('engines', []))
    return {'hosts': hosts, 'engines': engines}


def get_tts_plan() -> dict[str, object]:
    """Return the active primary/fallback TTS provider plan."""
    providers = _provider_map()
    try:
        primary_key = Setting.get('tts_primary_route').strip()
    except Exception:  # noqa: BLE001 - a DB hiccup must never kill TTS routing
        primary_key = ''
    if not primary_key:
        primary_key = os.environ.get('AKS_TTS_PRIMARY', DEFAULT_PRIMARY)
    primary = providers.get(primary_key)
    if primary is None or not primary.enabled:
        primary = providers.get(DEFAULT_PRIMARY)
    if primary is None:
        primary = next((p for p in providers.values() if p.enabled), None)
    if primary is None:
        return {'primary': None, 'fallbacks': []}

    try:
        fallback_raw = Setting.get('tts_fallback_routes').strip()
    except Exception:  # noqa: BLE001
        fallback_raw = ''
    if not fallback_raw:
        fallback_raw = os.environ.get('AKS_TTS_FALLBACKS', ','.join(DEFAULT_FALLBACKS))
    fallback_keys = fallback_raw.split(',')
    fallbacks = []
    seen = {primary.key}
    for key in fallback_keys:
        key = key.strip()
        if not key or key in seen:
            continue
        provider = providers.get(key)
        if provider is not None and provider.enabled:
            fallbacks.append(provider)
            seen.add(key)
    return {'primary': primary, 'fallbacks': fallbacks}


def _provider_payload(provider: TTSProvider) -> dict[str, object]:
    """Serialize non-secret provider metadata (never the API key)."""
    return {
        'key': provider.key,
        'label': provider.label,
        'kind': provider.kind,
        'enabled': provider.enabled,
        'built_in': provider.built_in,
        'host': provider.host,
        'user': provider.user,
        'model_name': provider.model_name,
        'voice': provider.voice,
        'voices': provider.voices or [],
        'key_env': provider.key_env,
        'has_key': bool(provider.key_env and os.environ.get(provider.key_env)),
    }


def get_tts_settings() -> dict[str, object]:
    """Return the provider catalog and active selection for the settings UI."""
    plan = get_tts_plan()
    return {
        'primary': _provider_payload(plan['primary']) if plan['primary'] else None,
        'fallbacks': [_provider_payload(p) for p in plan['fallbacks']],
        'providers': [_provider_payload(p) for p in _all_providers()],
    }


def _generic_ssh_command(provider: TTSProvider, *args: str) -> list[str]:
    """Build an SSH command for a user-added local_ssh provider."""
    known_hosts = getattr(provider, 'known_hosts', '') or f'{provider.ssh_key_path}.known_hosts'
    return [
        'ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={known_hosts}',
        '-i', provider.ssh_key_path, f'{provider.user}@{provider.host}', *args,
    ]


def _generate_kokoro(provider: TTSProvider, text: str, output: Path, timeout: int, speed: float | None = None) -> dict[str, object]:
    """Run Kokoro over SSH on the PC."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    remote_output = f'/tmp/aks-kokoro-{os.urandom(4).hex()}.wav'
    command = provider.remote_command.format(voice=provider.voice, output=remote_output, text=shlex.quote(text))
    if speed is not None and speed != 1.0:
        command += f' -s {speed}'
    remote = ' '.join(['timeout', '-k', '5', f'{timeout}s', 'bash', '-c', shlex.quote(command)])
    try:
        proc = _run_bounded_process(_pc_ssh_command(remote), timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise TTSUnavailableError(f'Kokoro TTS timed out after {timeout}s') from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-500:]
        raise TTSUnavailableError(f'Kokoro TTS failed (exit {proc.returncode}): {detail}')
    scp = [
        'scp', '-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={PC_SSH_KNOWN_HOSTS}',
        '-i', PC_SSH_KEY, f'{PC_USER}@{PC_HOST}:{remote_output}', str(output),
    ]
    copy = _run_bounded_process(scp, timeout=min(timeout, 90))
    if copy.returncode != 0:
        raise TTSUnavailableError(f'Could not copy Kokoro WAV: {(copy.stderr or copy.stdout).strip()[-500:]}')
    metadata = _validate_wav(output)
    return {
        'duration_seconds': metadata['duration_seconds'],
        'bytes': metadata['bytes'],
        'model': provider.model_name,
        'host': provider.host,
        'route': provider.key,
    }


def _generate_http(provider: TTSProvider, text: str, output: Path, timeout: int, speed: float | None = None) -> dict[str, object]:
    """POST to an HTTP TTS endpoint (ElevenLabs-style)."""
    api_key = os.environ.get(provider.key_env, '') if provider.key_env else ''
    if not api_key:
        raise TTSUnavailableError(f'TTS provider {provider.key} has no API key configured')
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    url = provider.base_url.format(voice=provider.voice)
    payload = {'text': text, 'model_id': provider.model_name}
    if speed is not None:
        payload['speed'] = speed
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        url, data=body, method='POST',
        headers={'Content-Type': 'application/json', 'xi-api-key': api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read()
    except Exception as exc:  # noqa: BLE001
        raise TTSUnavailableError(f'HTTP TTS failed: {exc}') from exc
    if not data:
        raise TTSUnavailableError('HTTP TTS returned empty audio')
    output.write_bytes(data)
    metadata = _validate_wav(output)
    return {
        'duration_seconds': metadata['duration_seconds'],
        'bytes': metadata['bytes'],
        'model': provider.model_name,
        'host': provider.base_url,
        'route': provider.key,
    }


def _dispatch(provider: TTSProvider, text: str, output: Path, timeout: int, seed: int | None = None, speed: float | None = None) -> dict[str, object]:
    """Dispatch a single provider by kind."""
    if provider.kind == TTSProvider.Kind.HTTP:
        return _generate_http(provider, text, output, timeout, speed=speed)
    if provider.key == 'ella-pc':
        profile = PC_PROFILES['ella-v1-17b']
        return _generate_pc_profile_speech(text, output, profile, timeout, seed=seed)
    if provider.key == 'ella-jetson':
        return _generate_jetson_speech(text, output, JETSON_FALLBACK_MODEL, timeout)
    if provider.key == 'kokoro':
        return _generate_kokoro(provider, text, output, timeout, speed=speed)
    raise TTSUnavailableError(f'Unsupported local_ssh provider: {provider.key}')


def save_tts_selection(primary_key, fallback_keys):
    """Validate and persist the active TTS provider selection."""
    primary_key = str(primary_key or '')
    if not isinstance(fallback_keys, list):
        raise ValueError('fallbacks must be a list of provider keys')
    fallback_keys = [str(k) for k in fallback_keys]
    if len(fallback_keys) > 8:
        raise ValueError('at most 8 TTS fallbacks are allowed')
    if len(set(fallback_keys)) != len(fallback_keys):
        raise ValueError('TTS fallbacks must not contain duplicates')

    providers = _provider_map()
    primary = providers.get(primary_key)
    if primary is None or not primary.enabled:
        raise ValueError('primary must name an enabled TTS provider')
    if primary_key in fallback_keys:
        raise ValueError('primary cannot also be a fallback')
    for key in fallback_keys:
        provider = providers.get(key)
        if provider is None or not provider.enabled:
            raise ValueError(f'fallback is not an enabled TTS provider: {key}')

    Setting.set('tts_primary_route', primary_key)
    Setting.set('tts_fallback_routes', ','.join(fallback_keys))
    # Same-process fast path; the persisted Setting is what the worker reads.
    os.environ['AKS_TTS_PRIMARY'] = primary_key
    os.environ['AKS_TTS_FALLBACKS'] = ','.join(fallback_keys)
    return get_tts_settings()


def handle_tts_provider(data):
    """Create or update a TTS provider; API keys never enter this payload."""
    if not isinstance(data, dict):
        raise ValueError('tts_provider must be an object')
    action = data.get('action', 'create')
    key = str(data.get('key') or '').strip().lower()
    if not key or len(key) > 64 or not key.replace('-', '').isalnum() or not key[0].isalnum():
        raise ValueError('key must contain 1-64 lowercase letters, numbers, or hyphens')

    if action == 'create':
        if TTSProvider.objects.filter(key=key).exists():
            raise ValueError(f'TTS provider already exists: {key}')
        label = str(data.get('label') or '').strip()
        if not label or len(label) > 120:
            raise ValueError('label must contain 1-120 characters')
        kind = str(data.get('kind') or '').strip()
        if kind not in dict(TTSProvider.Kind.choices):
            raise ValueError(f'kind must be one of: {", ".join(dict(TTSProvider.Kind.choices))}')
        TTSProvider.objects.create(
            key=key,
            label=label,
            kind=kind,
            host=str(data.get('host') or '').strip(),
            user=str(data.get('user') or '').strip(),
            ssh_key_path=str(data.get('ssh_key_path') or '').strip(),
            known_hosts=str(data.get('known_hosts') or '').strip(),
            model_name=str(data.get('model_name') or '').strip(),
            voice=str(data.get('voice') or '').strip(),
            remote_command=str(data.get('remote_command') or '').strip(),
            base_url=str(data.get('base_url') or '').strip(),
            key_env=str(data.get('key_env') or '').strip(),
            enabled=bool(data.get('enabled', True)),
            built_in=False,
        )
        return

    try:
        provider = TTSProvider.objects.get(key=key)
    except TTSProvider.DoesNotExist as exc:
        raise ValueError(f'TTS provider not found: {key}') from exc

    if action not in {'update', 'toggle'}:
        raise ValueError('tts_provider action must be create, update, or toggle')
    for field in ('label', 'host', 'user', 'ssh_key_path', 'known_hosts', 'model_name', 'voice', 'remote_command', 'base_url', 'key_env'):
        if field in data:
            setattr(provider, field, str(data[field] or '').strip())
    if 'kind' in data:
        kind = str(data['kind']).strip()
        if kind not in dict(TTSProvider.Kind.choices):
            raise ValueError(f'kind must be one of: {", ".join(dict(TTSProvider.Kind.choices))}')
        provider.kind = kind
    if action == 'toggle' or 'enabled' in data:
        enabled = bool(data.get('enabled'))
        if not enabled:
            plan = get_tts_plan()
            active_keys = {plan['primary'].key if plan['primary'] else None, *(p.key for p in plan['fallbacks'])}
            if provider.key in active_keys:
                raise ValueError('select a different TTS provider before disabling the active one')
        provider.enabled = enabled
    provider.save()


def generate_with_providers(
    text: str,
    output: Path,
    timeout: int,
    seed: int | None = None,
) -> dict[str, object]:
    """Generate audio trying the primary provider then each fallback."""
    plan = get_tts_plan()
    providers = [plan['primary'], *plan['fallbacks']]
    providers = [p for p in providers if p is not None]
    if not providers:
        raise TTSUnavailableError('No TTS providers are configured')
    errors = []
    for provider in providers:
        try:
            return _dispatch(provider, text, output, timeout, seed=seed)
        except (TTSUnavailableError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
            errors.append(f'{provider.key}: {exc}')
    raise TTSUnavailableError('All TTS providers failed: ' + '; '.join(errors))

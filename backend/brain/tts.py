"""Ella-only TTS routing for Signal Desk voice summaries.

The dashboard uses Qwen3-TTS 1.7B Ella on the PC whenever the PC is online.
If the PC is offline it uses the Jetson Ella engine, and only wakes the PC if
that fallback fails. A PC woken for a run is shut down when the run closes.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.parse
import urllib.request
import wave
from pathlib import Path

HELPER = (
    Path.home()
    / '.hermes'
    / 'skills'
    / 'media'
    / 'ai-news-workstation-tts'
    / 'scripts'
    / 'generate_workstation_tts.py'
)
# Public dashboard profile: all dashboard audio is Ella.
# The PC uses the established Qwen3-TTS 1.7B Ella LoRA baseline. The adapter
# is configurable so a freshly approved Ella variant can be selected without
# changing the routing contract or exposing a credential to the browser.
DEFAULT_MODEL = 'ella-v1-17b'
DAILY_MODEL = os.environ.get('AKS_DAILY_TTS_MODEL', DEFAULT_MODEL)
DEFAULT_LANGUAGE = 'en'
MAX_SCRIPT_CHARS = 24000
GENERATION_TIMEOUT = 600  # seconds per individual bounded TTS operation
DEEP_TTS_SPEED = 0.85  # slower, more relaxed speech for deep-dive briefings
PC_MODELS: set[str] = set()
JETSON_MODELS = {'ella-v1-06b'}
JETSON_FALLBACK_MODEL = 'ella-v1-06b'
JETSON_HARNESS_MODELS = {'ella-v1-06b': 'ella-v1-06b'}
PC_QWEN_PYTHON = '/home/kosello/.venvs/qwen3-tts-venv/bin/python3'
PC_QWEN_INFER = '/home/kosello/Qwen3-TTS/finetuning/infer_lora_custom_voice.py'
PC_QWEN_BASE = (
    '/mnt/ai-models/hf-cache/hub/'
    'models--Qwen--Qwen3-TTS-12Hz-1.7B-Base/snapshots/'
    'fd4b254389122332181a7c3db7f27e918eec64e3'
)
# Voice identity is independent from host selection. The requested public
# profile is PC Ella 1.7B; the router uses Ella 0.6B on Jetson as fallback.
PC_PROFILES = {
    'ella-v1-17b': {
        'speaker': 'ella',
        'adapter': os.environ.get(
            'AKS_PC_ELLA_ADAPTER_DIR',
            '/home/kosello/qwen-ella-lora/checkpoint-epoch-9',
        ),
    },
}
PC_VOICE_PROFILES = PC_PROFILES
JETSON_VOICE_PROFILES = frozenset(JETSON_MODELS)
# Jetson's internal fallback profile is not a separately selectable dashboard
# model. Public generation requests must name the PC Ella profile.
SUPPORTED_MODELS = set(PC_PROFILES)
PC_HOST = os.environ.get('AKS_PC_TTS_HOST', '192.168.1.20')
PC_USER = os.environ.get('AKS_PC_TTS_USER', 'kosello')
PC_SSH_KEY = os.environ.get('AKS_PC_TTS_SSH_KEY', '/run/secrets/pc-tts-key')
PC_SSH_KNOWN_HOSTS = os.environ.get('AKS_PC_TTS_KNOWN_HOSTS', '/run/secrets/pc-tts-known-hosts')
PI_CONTROL_URL = os.environ.get('AKS_PI_PC_CONTROL_URL', 'http://192.168.1.3:40001')
PI_CONTROL_TOKEN = os.environ.get('AKS_PI_PC_CONTROL_TOKEN', '')
PI_CONTROL_TOKEN_FILE = os.environ.get('AKS_PI_PC_CONTROL_TOKEN_FILE', '/run/secrets/pi-pc-control-token')
if not PI_CONTROL_TOKEN and Path(PI_CONTROL_TOKEN_FILE).is_file():
    PI_CONTROL_TOKEN = Path(PI_CONTROL_TOKEN_FILE).read_text().strip()
PC_SSH_TIMEOUT = int(os.environ.get('AKS_PC_TTS_SSH_TIMEOUT', '4'))
JETSON_HOST = os.environ.get('AKS_JETSON_TTS_HOST', '192.168.1.21')
JETSON_USER = os.environ.get('AKS_JETSON_TTS_USER', 'kosello')
JETSON_SSH_KEY = os.environ.get('AKS_JETSON_TTS_SSH_KEY', '/run/secrets/jetson-tts-key')
JETSON_SSH_KNOWN_HOSTS = os.environ.get(
    'AKS_JETSON_TTS_KNOWN_HOSTS', '/run/secrets/jetson-known-hosts'
)
JETSON_SSH_TIMEOUT = int(os.environ.get('AKS_JETSON_TTS_SSH_TIMEOUT', '8'))
JETSON_HARNESS = os.environ.get(
    'AKS_JETSON_TTS_HARNESS',
    '/home/kosello/tts-test/scripts/run_tts.sh',
)
JETSON_OUTPUT_DIR = '/home/kosello/tts-test/output'
JETSON_MAX_AUDIO_LENGTH = int(os.environ.get('AKS_JETSON_TTS_MAX_AUDIO_LENGTH', '360'))
JETSON_CHUNK_MAX_CHARS = 600
MAX_WAV_BYTES = int(os.environ.get('AKS_TTS_MAX_WAV_BYTES', str(256 * 1024 * 1024)))
MAX_WAV_DURATION_SECONDS = int(os.environ.get('AKS_TTS_MAX_WAV_SECONDS', '3600'))


class TTSUnavailableError(RuntimeError):
    """Raised when the workstation TTS cannot be reached or fails."""


def _terminate_process_group(process: subprocess.Popen) -> None:
    """Stop a timed-out TTS process and every child it spawned."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        # The process group should already be gone; this is only a final reap
        # fallback for unusual runtimes that do not honor group signals.
        process.kill()
        process.wait(timeout=5)


def _run_bounded_process(
    command: list[str],
    *,
    timeout: int,
    input_text: str | None = None,
) -> subprocess.CompletedProcess:
    """Run an external TTS command with a killable process group."""
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input_text is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate_process_group(process)
        raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _pc_ssh_command(*args: str) -> list[str]:
    return [
        'ssh', '-T', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={PC_SSH_TIMEOUT}',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={PC_SSH_KNOWN_HOSTS}', '-i', PC_SSH_KEY,
        f'{PC_USER}@{PC_HOST}', *args,
    ]


def _jetson_ssh_command(*args: str) -> list[str]:
    return [
        'ssh', '-T', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={JETSON_SSH_TIMEOUT}',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={JETSON_SSH_KNOWN_HOSTS}',
        '-i', JETSON_SSH_KEY, f'{JETSON_USER}@{JETSON_HOST}', *args,
    ]


def pc_is_available() -> bool:
    """Return true only when the PC SSH endpoint is reachable now."""
    if not Path(PC_SSH_KEY).is_file() or not Path(PC_SSH_KNOWN_HOSTS).is_file():
        return False
    try:
        result = subprocess.run(
            _pc_ssh_command('true'), capture_output=True, text=True,
            timeout=PC_SSH_TIMEOUT + 1, check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _pi_control(action: str) -> None:
    """Call the authenticated Pi power-control endpoint."""
    if not PI_CONTROL_TOKEN:
        raise TTSUnavailableError('PC power control is not configured')
    query = urllib.parse.urlencode({'t': PI_CONTROL_TOKEN})
    with urllib.request.urlopen(f'{PI_CONTROL_URL}/{action}?{query}', timeout=10) as response:
        if response.status not in (200, 202):
            raise TTSUnavailableError(f'Pi PC control returned HTTP {response.status}')


def wake_pc() -> None:
    _pi_control('wol_pc')


def shutdown_pc() -> None:
    _pi_control('shutdown_pc')


def _wait_for_pc(timeout: int = 180) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pc_is_available():
            return True
        time.sleep(5)
    return False


def tts_available() -> bool:
    """Whether at least one configured TTS execution route can be attempted."""
    return bool(JETSON_HOST and JETSON_HARNESS) or HELPER.is_file() or bool(PI_CONTROL_TOKEN) or bool(PC_PROFILES)


def _provider_plan_available() -> bool:
    """Whether the pluggable TTS provider table has any enabled providers."""
    try:
        from brain.models import TTSProvider
        return TTSProvider.objects.filter(enabled=True).exists()
    except Exception:  # noqa: BLE001 - pre-migration startup
        return False


def _split_jetson_text(text: str, max_chars: int = JETSON_CHUNK_MAX_CHARS) -> list[str]:
    """Split a script into sentence-aligned chunks for the bounded Jetson engine."""
    if max_chars < 80:
        raise ValueError('Jetson chunk size must be at least 80 characters')
    normalized = re.sub(r'\s+', ' ', text).strip()
    if not normalized:
        return []
    sentences = re.split(r'(?<=[.!?])\s+', normalized)
    chunks: list[str] = []
    current: list[str] = []
    current_chars = 0

    def flush() -> None:
        nonlocal current, current_chars
        if current:
            chunks.append(' '.join(current))
            current = []
            current_chars = 0

    for sentence in sentences:
        if not sentence:
            continue
        if len(sentence) > max_chars:
            flush()
            words = sentence.split()
            piece: list[str] = []
            piece_chars = 0
            for word in words:
                extra = len(word) + (1 if piece else 0)
                if piece and piece_chars + extra > max_chars:
                    chunks.append(' '.join(piece))
                    piece = []
                    piece_chars = 0
                piece.append(word)
                piece_chars += len(word) + (1 if piece_chars else 0)
            if piece:
                chunks.append(' '.join(piece))
            continue
        extra = len(sentence) + (1 if current else 0)
        if current and current_chars + extra > max_chars:
            flush()
        current.append(sentence)
        current_chars += len(sentence) + (1 if current_chars else 0)
    flush()
    return chunks


def _build_jetson_remote_command(model: str, name: str, timeout: int | None = None) -> list[str]:
    """Build a shell-safe SSH command; narration is supplied through stdin."""
    harness_model = JETSON_HARNESS_MODELS.get(model, model)
    remote_code = (
        'import subprocess,sys; '
        'model,name,maxlen=sys.argv[1:]; '
        'text=sys.stdin.read(); '
        f'raise SystemExit(subprocess.run([{json.dumps(JETSON_HARNESS)}, {json.dumps(harness_model)}, text, name, maxlen], check=False).returncode)'
    )
    remote_command = ' '.join([
        'timeout',
        '-k',
        '5',
        shlex.quote(f'{timeout}s') if timeout is not None else '3600s',
        'python3',
        '-c',
        shlex.quote(remote_code),
        shlex.quote(model),
        shlex.quote(name),
        shlex.quote(str(JETSON_MAX_AUDIO_LENGTH)),
    ])
    return _jetson_ssh_command(remote_command)


def _build_jetson_cleanup_command(name: str) -> list[str]:
    """Build a command that removes one temporary remote harness run."""
    remote_code = (
        'from pathlib import Path; import sys; '
        f'root=Path({json.dumps(JETSON_OUTPUT_DIR)}); '
        'name=sys.argv[1]; '
        "[p.unlink(missing_ok=True) for p in root.glob(name + '.*')]"
    )
    remote_command = ' '.join([
        'python3',
        '-c',
        shlex.quote(remote_code),
        shlex.quote(name),
    ])
    return _jetson_ssh_command(remote_command)


def _validate_wav(path: Path) -> dict[str, object]:
    """Read bounded PCM WAV metadata before accepting remote audio."""
    path = Path(path)
    size = path.stat().st_size
    if size <= 44 or size > MAX_WAV_BYTES:
        raise ValueError(f'WAV size outside allowed bounds: {path}')
    with wave.open(str(path), 'rb') as wav_file:
        channels = wav_file.getnchannels()
        sample_rate = wav_file.getframerate()
        frames = wav_file.getnframes()
        sample_width = wav_file.getsampwidth()
        compression = wav_file.getcomptype()
    if channels < 1 or sample_rate < 1 or frames < 1 or sample_width < 1 or compression != 'NONE':
        raise ValueError(f'Invalid WAV metadata: {path}')
    expected_audio_bytes = frames * channels * sample_width
    duration = frames / sample_rate
    if expected_audio_bytes > size or duration > MAX_WAV_DURATION_SECONDS:
        raise ValueError(f'WAV metadata exceeds allowed bounds: {path}')
    return {
        'channels': channels,
        'sample_rate': sample_rate,
        'frames': frames,
        'sample_width_bytes': sample_width,
        'duration_seconds': round(duration, 2),
        'bytes': size,
    }


def _copy_wav_frames(source: wave.Wave_read, target: wave.Wave_write) -> None:
    remaining = source.getnframes()
    while remaining:
        data = source.readframes(min(65536, remaining))
        if not data:
            raise ValueError('Truncated WAV frame data')
        frame_bytes = source.getnchannels() * source.getsampwidth()
        if len(data) % frame_bytes:
            raise ValueError('Malformed WAV frame data')
        copied = len(data) // frame_bytes
        target.writeframesraw(data)
        remaining -= copied


def _concat_wavs(inputs: list[Path], output: Path) -> dict[str, object]:
    """Concatenate compatible PCM WAV chunks atomically without unbounded RAM."""
    if not inputs:
        raise ValueError('No WAV chunks to concatenate')
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f'.{output.name}.{uuid.uuid4().hex}.part')
    params = None
    try:
        with wave.open(str(partial), 'wb') as target:
            for path in inputs:
                _validate_wav(path)
                with wave.open(str(path), 'rb') as source:
                    current = (
                        source.getnchannels(),
                        source.getsampwidth(),
                        source.getframerate(),
                        source.getcomptype(),
                    )
                    if params is None:
                        params = current
                        target.setnchannels(current[0])
                        target.setsampwidth(current[1])
                        target.setframerate(current[2])
                    elif current != params:
                        raise ValueError(f'Incompatible WAV metadata: {path}')
                    _copy_wav_frames(source, target)
        _validate_wav(partial)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    return _validate_wav(output)


def _build_jetson_scp_command(remote_wav: str, output: Path) -> list[str]:
    return [
        'scp', '-q', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={JETSON_SSH_TIMEOUT}',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={JETSON_SSH_KNOWN_HOSTS}',
        '-i', JETSON_SSH_KEY, f'{JETSON_USER}@{JETSON_HOST}:{remote_wav}', str(output),
    ]


def _generate_jetson_chunk(text: str, model: str, name: str, output: Path, timeout: int) -> dict[str, object]:
    """Run one bounded chunk through the live Jetson harness and copy it back."""
    remote_wav = f'{JETSON_OUTPUT_DIR}/{name}.wav'
    try:
        try:
            generation = _run_bounded_process(
                _build_jetson_remote_command(model, name, timeout),
                input_text=text,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise TTSUnavailableError(
                f'Jetson TTS timed out after {timeout}s (model {model})'
            ) from exc
        except OSError as exc:
            raise TTSUnavailableError(f'Could not reach Jetson TTS: {exc}') from exc
        if generation.returncode != 0:
            detail = (generation.stderr or generation.stdout or '').strip()[-500:]
            raise TTSUnavailableError(
                f'Jetson TTS failed (exit {generation.returncode}): {detail}'
            )

        copy = _run_bounded_process(
            _build_jetson_scp_command(remote_wav, output), timeout=60
        )
        if copy.returncode != 0:
            raise TTSUnavailableError(
                f'Could not copy Jetson WAV: {(copy.stderr or copy.stdout).strip()[-500:]}'
            )
        try:
            return _validate_wav(output)
        except (OSError, ValueError, wave.Error) as exc:
            raise TTSUnavailableError(f'Jetson returned an invalid WAV: {exc}') from exc
    finally:
        try:
            _run_bounded_process(
                _build_jetson_cleanup_command(name), timeout=30
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


def _generate_jetson_speech(text: str, output: Path, model: str, timeout: int) -> dict[str, object]:
    """Generate a long script as bounded chunks on the Jetson and join them."""
    chunks = _split_jetson_text(text)
    if not chunks:
        raise TTSUnavailableError('TTS text is empty')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='aks-jetson-tts-') as temp_dir:
        chunk_paths: list[Path] = []
        for index, chunk in enumerate(chunks, 1):
            name = f'aks-tts-{uuid.uuid4().hex}'
            chunk_path = Path(temp_dir) / f'chunk-{index:03d}.wav'
            # Each persisted pipeline chunk gets its own timeout.  A long
            # briefing must not consume one global deadline before later
            # chunks are attempted or resumable.
            _generate_jetson_chunk(chunk, model, name, chunk_path, timeout)
            chunk_paths.append(chunk_path)
        metadata = _concat_wavs(chunk_paths, output)
    return {
        'duration_seconds': metadata['duration_seconds'],
        'bytes': metadata['bytes'],
        'model': model,
        'host': JETSON_HOST,
        'route': 'jetson',
    }


def _build_pc_remote_command(profile: dict[str, str], remote_output: str, seed: int | None = None, timeout: int | None = None) -> list[str]:
    """Build a secure PC Qwen command; narration travels only on SSH stdin."""
    resolved_seed = int(seed) if seed is not None else 101
    remote_code = (
        'import subprocess,sys; '
        'text=sys.stdin.read(); output=sys.argv[1]; '
        f'command=[{PC_QWEN_PYTHON!r}, {PC_QWEN_INFER!r}, '
        f'"--base_model_path", {PC_QWEN_BASE!r}, '
        f'"--adapter_path", {profile["adapter"]!r}, '
        f'"--speaker_name", {profile["speaker"]!r}, '
        '"--text", text, "--language", "english", '
        '"--lora_scale", "0.3", "--seed", str(' + str(resolved_seed) + '), '
        '"--max_new_tokens", "400", "--attn_implementation", "sdpa", '
        '"--output_wav", output]; '
        'raise SystemExit(subprocess.run(command, check=False).returncode)'
    )
    remote_command = ' '.join([
        'timeout',
        '-k',
        '5',
        shlex.quote(f'{timeout}s') if timeout is not None else '3600s',
        'python3',
        '-c', shlex.quote(remote_code), shlex.quote(str(remote_output)),
    ])
    return _pc_ssh_command(remote_command)


def _build_pc_scp_command(remote_output: str, local_output: Path) -> list[str]:
    """Copy a PC WAV using the same pinned host key as the SSH invocation."""
    return [
        'scp', '-q', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={PC_SSH_TIMEOUT}',
        '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={PC_SSH_KNOWN_HOSTS}',
        '-i', PC_SSH_KEY, f'{PC_USER}@{PC_HOST}:{remote_output}', str(local_output),
    ]


def _cleanup_pc_remote_output(remote_output: str) -> None:
    """Best-effort remove a UUID-scoped temporary remote WAV."""
    remote_code = (
        'from pathlib import Path; import sys; '
        'Path(sys.argv[1]).unlink(missing_ok=True)'
    )
    remote_command = ' '.join([
        'python3', '-c', shlex.quote(remote_code), shlex.quote(remote_output),
    ])
    try:
        _run_bounded_process(
            _pc_ssh_command(remote_command), timeout=PC_SSH_TIMEOUT + 15
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _generate_pc_profile_speech(
    text: str,
    output: Path,
    profile: dict[str, str],
    timeout: int,
    seed: int | None = None,
) -> dict[str, object]:
    """Generate Ella/Kate through the verified remote Qwen runtime on the PC."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    remote_output = f'/tmp/aks-qwen-{uuid.uuid4().hex}.wav'
    partial = output.with_name(f'.{output.name}.{uuid.uuid4().hex}.part')
    try:
        try:
            generation = _run_bounded_process(
                _build_pc_remote_command(profile, remote_output, seed, timeout),
                input_text=text,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise TTSUnavailableError(f'PC Qwen TTS timed out after {timeout}s') from exc
        except OSError as exc:
            raise TTSUnavailableError(f'Could not reach PC Qwen TTS: {exc}') from exc
        if generation.returncode != 0:
            detail = (generation.stderr or generation.stdout or '').strip()[-500:]
            raise TTSUnavailableError(f'PC Qwen TTS failed (exit {generation.returncode}): {detail}')
        try:
            copied = _run_bounded_process(
                _build_pc_scp_command(remote_output, partial),
                timeout=min(timeout, 90),
            )
        except subprocess.TimeoutExpired as exc:
            raise TTSUnavailableError('Timed out while copying PC Qwen WAV') from exc
        if copied.returncode != 0:
            detail = (copied.stderr or copied.stdout or '').strip()[-500:]
            raise TTSUnavailableError(f'Could not copy PC Qwen WAV: {detail}')
        try:
            metadata = _validate_wav(partial)
        except (OSError, ValueError, wave.Error) as exc:
            raise TTSUnavailableError(f'PC Qwen returned an invalid WAV: {exc}') from exc
        os.replace(partial, output)
        return {
            'duration_seconds': metadata['duration_seconds'],
            'bytes': metadata['bytes'],
            'model': next((name for name, candidate in PC_PROFILES.items() if candidate == profile), DAILY_MODEL),
            'host': 'pc',
            'route': 'pc',
        }
    finally:
        partial.unlink(missing_ok=True)
        _cleanup_pc_remote_output(remote_output)


def _generate_profile_with_routing(
    text: str,
    output: Path,
    model: str,
    timeout: int,
    seed: int | None = None,
) -> dict[str, object]:
    """One-shot profile routing; durable jobs reuse a session across chunks."""
    with TTSRoutingSession(model, timeout, prefer_host='pc') as session:
        return session.generate(text, output, timeout=timeout, seed=seed)


def _generate_pc_speech(text: str, output: Path, model: str, timeout: int) -> dict:
    """Generate on the PC through the existing workstation helper."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    proc = _run_bounded_process(
        [sys.executable, str(HELPER), '--model', model, '--text', text,
         '--output', str(output), '--overwrite', '--timeout', str(timeout)],
        timeout=timeout + 30,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-500:]
        raise TTSUnavailableError(f'Workstation TTS failed (exit {proc.returncode}): {detail}')
    if not output.is_file() or output.stat().st_size <= 44:
        raise TTSUnavailableError(f'Workstation TTS produced no audio at {output}')
    duration = 0.0
    try:
        for line in (proc.stdout or '').splitlines():
            if line.strip().startswith('{'):
                duration = float(json.loads(line)['duration_seconds'])
                break
    except (ValueError, TypeError, KeyError):
        pass
    if duration <= 0:
        duration = _validate_wav(output)['duration_seconds']
    return {'duration_seconds': duration, 'bytes': output.stat().st_size, 'model': model, 'host': PC_HOST}


class TTSRoutingSession:
    """One PC/Jetson decision lifecycle, reusable across durable audio chunks.

    When a run invokes WOL, the user's simple policy is applied literally: the
    session sends the shutdown command once when it closes.  A PC that was
    already reachable is never shut down.
    """

    def __init__(
        self,
        model: str,
        default_timeout: int = GENERATION_TIMEOUT,
        prefer_host: str = 'auto',
    ):
        self.model = model
        self.default_timeout = default_timeout
        self.pc_was_online = pc_is_available()
        self.pc_woken_by_job = False
        self.route = ""
        # prefer_host="jetson" keeps the PC asleep: generation goes Jetson-first
        # and only falls back to a WOL-backed PC if the Jetson cannot serve.
        # prefer_host="pc" is the inverse: story/one-shot audio leads with the
        # PC and wakes it when it is asleep; the session owns the shutdown.
        self._preferred_route: str | None = None
        if prefer_host == "pc":
            self._preferred_route = "pc"
        elif prefer_host != "jetson":
            self._preferred_route = "pc" if self.pc_was_online else None
        self._closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False

    def _generate_pc(self, text: str, output: Path, timeout: int, seed: int | None):
        if self.model in PC_PROFILES:
            profile = PC_PROFILES[self.model]
            if seed is None:
                return _generate_pc_profile_speech(text, output, profile, timeout)
            return _generate_pc_profile_speech(text, output, profile, timeout, seed=seed)
        return _generate_pc_speech(text, output, self.model, timeout)

    def _generate_jetson(self, text: str, output: Path, timeout: int):
        jetson_model = self.model if self.model in JETSON_MODELS else JETSON_FALLBACK_MODEL
        return _generate_jetson_speech(text, output, jetson_model, timeout)

    def _decorate(self, result: dict[str, object], route: str) -> dict[str, object]:
        payload = dict(result)
        payload['route'] = route
        payload['pc_was_online'] = self.pc_was_online
        payload['pc_woken_by_job'] = self.pc_woken_by_job
        self.route = route
        return payload

    def generate(
        self,
        text: str,
        output: Path,
        *,
        timeout: int | None = None,
        seed: int | None = None,
    ) -> dict[str, object]:
        timeout = int(timeout or self.default_timeout)
        # Preserve the old direct PC-helper path when a deployment has no
        # Pi power controller configured at all.
        if not PI_CONTROL_TOKEN and self.model in PC_MODELS:
            return self._decorate(self._generate_pc(text, output, timeout, seed), 'pc')

        if self._preferred_route in {'pc', 'wol_pc'}:
            try:
                route = 'wol_pc' if self.pc_woken_by_job else 'pc'
                return self._decorate(self._generate_pc(text, output, timeout, seed), route)
            except (OSError, subprocess.TimeoutExpired, TTSUnavailableError, ValueError, wave.Error):
                # A WOL-backed PC has already used the fallback and must surface
                # its PC error rather than repeatedly power-cycle it.
                if self.pc_woken_by_job:
                    raise
                if not self.pc_was_online and PI_CONTROL_TOKEN:
                    # Story-audio lead: the PC was asleep; wake it and retry
                    # there once before falling back to the Jetson.
                    wake_pc()
                    self.pc_woken_by_job = True
                    if not _wait_for_pc():
                        raise TTSUnavailableError('PC did not become reachable after Wake-on-LAN')
                    self._preferred_route = 'wol_pc'
                    return self._decorate(self._generate_pc(text, output, timeout, seed), 'wol_pc')
                self._preferred_route = None

        try:
            result = self._generate_jetson(text, output, timeout)
            self._preferred_route = 'jetson'
            return self._decorate(result, 'jetson')
        except (OSError, subprocess.TimeoutExpired, TTSUnavailableError, ValueError, wave.Error) as jetson_error:
            if self.pc_was_online or not PI_CONTROL_TOKEN:
                raise jetson_error
            if not self.pc_woken_by_job:
                wake_pc()
                self.pc_woken_by_job = True
            if not _wait_for_pc():
                raise TTSUnavailableError('PC did not become reachable after Wake-on-LAN')
            self._preferred_route = 'wol_pc'
            return self._decorate(self._generate_pc(text, output, timeout, seed), 'wol_pc')

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # The explicit requested rule: only a session that issued WOL sends
        # shutdown.  Existing online PCs are left untouched.
        if self.pc_woken_by_job:
            try:
                shutdown_pc()
            except Exception:  # noqa: BLE001 - do not mask TTS outcome
                pass


class ProviderPlanSession:
    """One decision lifecycle across the persisted provider plan.

    Briefing chunks dispatch through the TTSProvider plan (kokoro, Ella,
    or user-added engines) so the settings the user saves in the UI are
    the engines the briefing worker actually uses.  WOL semantics match
    the legacy session: a session that wakes the PC shuts it down on close.
    """

    def __init__(self, timeout: int = GENERATION_TIMEOUT, prefer_host: str = 'auto', speed: float | None = None):
        from brain import tts_routing
        self._routing = tts_routing
        self.default_timeout = timeout
        self.speed = speed
        self.route = ""
        self.pc_woken_by_job = False
        self._closed = False
        try:
            self.pc_was_online = bool(tts_routing.pc_is_available())
        except Exception:  # noqa: BLE001 - reachability probe must never kill a job
            self.pc_was_online = False
        self._prefer_host = (prefer_host or 'auto').strip().lower()
        plan = tts_routing.get_tts_plan()
        providers = [plan['primary'], *plan['fallbacks']]
        self._providers = [p for p in providers if p is not None]

    def _is_pc(self, provider) -> bool:
        return str(getattr(provider, 'host', '') or '') == PC_HOST

    def _is_jetson(self, provider) -> bool:
        return str(getattr(provider, 'host', '') or '') == JETSON_HOST

    def _ordered(self):
        """Plan order, grouped by the host policy for this session."""
        if self._prefer_host == 'jetson':
            return sorted(self._providers, key=lambda p: 0 if self._is_jetson(p) else 1)
        if self._prefer_host == 'pc':
            return sorted(self._providers, key=lambda p: 0 if self._is_pc(p) else 1)
        return sorted(self._providers, key=lambda p: 0 if (self.pc_was_online and self._is_pc(p)) else 1)

    def _wake_pc_once(self) -> bool:
        if self.pc_was_online or self.pc_woken_by_job:
            return True
        if not PI_CONTROL_TOKEN:
            return False
        wake_pc()
        self.pc_woken_by_job = True
        return _wait_for_pc()

    def generate(
        self,
        text: str,
        output: Path,
        *,
        timeout: int | None = None,
        seed: int | None = None,
        speed: float | None = None,
    ) -> dict[str, object]:
        timeout = int(timeout or self.default_timeout)
        speed = self.speed if speed is None else speed
        errors = []
        for provider in self._ordered():
            if self._is_pc(provider) and not (self.pc_was_online or self.pc_woken_by_job):
                if not self._wake_pc_once():
                    errors.append(f'{provider.key}: PC unreachable')
                    continue
            try:
                info = self._routing._dispatch(provider, text, output, timeout, seed=seed, speed=speed)
            except (TTSUnavailableError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
                errors.append(f'{provider.key}: {exc}')
                continue
            payload = dict(info)
            payload['route'] = provider.key
            payload['pc_was_online'] = self.pc_was_online
            payload.setdefault('pc_woken_by_job', self.pc_woken_by_job)
            self.route = provider.key
            return payload
        raise TTSUnavailableError('All TTS providers failed: ' + '; '.join(errors))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.pc_woken_by_job:
            try:
                shutdown_pc()
            except Exception:  # noqa: BLE001 - do not mask TTS outcome
                pass


def open_briefing_tts_session(
    model: str = DAILY_MODEL,
    timeout: int = GENERATION_TIMEOUT,
    prefer_host: str = 'auto',
    speed: float | None = None,
):
    """Open one route decision for a multi-chunk briefing.

    Dispatches through the persisted provider plan (the selection the
    briefing worker can see) whenever any provider is enabled; keeps the
    legacy Ella session only for pre-migration deployments with none.

    ``speed`` is threaded to providers that support a speed flag (Kokoro,
    HTTP); Ella/Qwen ignore it.
    """
    if _provider_plan_available():
        from brain import tts_routing  # late import: avoid module cycle
        return ProviderPlanSession(timeout=timeout, prefer_host=prefer_host, speed=speed)
    return TTSRoutingSession(model, timeout, prefer_host=prefer_host)


def _generate_with_routing(text: str, output: Path, model: str, timeout: int) -> dict:
    """One-shot legacy-model routing; durable jobs reuse a session."""
    with TTSRoutingSession(model, timeout) as session:
        return session.generate(text, output, timeout=timeout)


def generate_speech(
    text: str,
    output: Path,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    timeout: int = GENERATION_TIMEOUT,
    seed: int | None = None,
) -> dict:
    """Generate a WAV for `text` on the configured local TTS host.

    Returns {'duration_seconds': float, 'bytes': int, 'model': str}.
    Raises TTSUnavailableError on any failure.
    """
    text = (text or '').strip()
    if not text:
        raise TTSUnavailableError('TTS text is empty')
    if len(text) > MAX_SCRIPT_CHARS:
        raise TTSUnavailableError(
            f'TTS script exceeds the {MAX_SCRIPT_CHARS}-char safety cap'
        )
    if model not in SUPPORTED_MODELS:
        raise TTSUnavailableError(
            f'Unsupported TTS model {model!r}; '
            f'choose from: {", ".join(sorted(SUPPORTED_MODELS))}'
        )
    # Pluggable provider routing: dispatch through the configured TTS provider
    # plan (Kokoro, Ella PC/Jetson, or a user-added HTTP/local_ssh provider).
    # Falls back to the legacy Ella path only when no providers are seeded
    # (pre-migration safety).
    try:
        from brain.tts_routing import generate_with_providers
        return generate_with_providers(text, output, timeout, seed=seed)
    except TTSUnavailableError:
        # If the provider plan is empty (no providers seeded), fall through to
        # the legacy Ella routing below.
        if not _provider_plan_available():
            pass
        else:
            raise
    if model in PC_PROFILES:
        return _generate_profile_with_routing(text, output, model, timeout, seed=seed)
    if model in PC_MODELS:
        return _generate_with_routing(text, output, model, timeout)
    if not tts_available():
        raise TTSUnavailableError(f'Workstation TTS helper not found: {HELPER}')

    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        str(HELPER),
        '--model', model,
        '--text', text,
        '--output', str(output),
        '--overwrite',
        '--timeout', str(timeout),
    ]
    try:
        proc = _run_bounded_process(cmd, timeout=timeout + 30)
    except subprocess.TimeoutExpired as exc:
        raise TTSUnavailableError(
            f'Workstation TTS timed out after {timeout}s (model {model})'
        ) from exc
    except OSError as exc:
        raise TTSUnavailableError(f'Could not run workstation TTS: {exc}') from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-500:]
        raise TTSUnavailableError(
            f'Workstation TTS failed (exit {proc.returncode}): {detail}'
        )

    if not output.is_file() or output.stat().st_size <= 44:
        raise TTSUnavailableError(f'Workstation TTS produced no audio at {output}')

    # Parse the helper's JSON result (printed to stdout).
    duration = 0.0
    try:
        for line in (proc.stdout or '').splitlines():
            line = line.strip()
            if line.startswith('{'):
                data = json.loads(line)
                duration = float(data.get('duration_seconds', 0.0))
                break
    except (ValueError, TypeError):
        pass
    if duration <= 0:
        # Fallback: read the WAV header directly.
        try:
            import wave
            with wave.open(str(output), 'rb') as wav:
                duration = wav.getnframes() / wav.getframerate()
        except Exception:  # noqa: BLE001 — duration is cosmetic
            duration = 0.0

    return {
        'duration_seconds': round(duration, 2),
        'bytes': output.stat().st_size,
        'model': model,
    }

"""Workstation TTS service for voice summaries.

Generates speech on the user's RTX workstation (ssh pc) via the
ai-news-workstation-tts helper, which runs one model in an isolated
remote process, serializes generation with a workstation lock, copies
the WAV back with scp, and validates it locally.

The default model is higgs (best daily-digest quality per the
ai-news-workstation-tts skill); kokoro is the fast fallback.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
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
DEFAULT_MODEL = 'higgs'
DAILY_MODEL = os.environ.get('AKS_DAILY_TTS_MODEL', 'ella-v1-06b')
DEFAULT_LANGUAGE = 'en'
MAX_SCRIPT_CHARS = 5000
GENERATION_TIMEOUT = 600  # seconds; includes remote model load + generation
PC_MODELS = {'higgs', 'kokoro', 'qwen', 'voxcpm', 'orpheus'}
JETSON_MODELS = {'kate-v1-06b', 'ella-v1-06b'}
SUPPORTED_MODELS = PC_MODELS | JETSON_MODELS
JETSON_HOST = os.environ.get('AKS_JETSON_TTS_HOST', 'jetson')
JETSON_HARNESS = os.environ.get(
    'AKS_JETSON_TTS_HARNESS',
    '/home/kosello/tts-test/scripts/run_tts.sh',
)
JETSON_OUTPUT_DIR = '/home/kosello/tts-test/output'
JETSON_MAX_AUDIO_LENGTH = int(os.environ.get('AKS_JETSON_TTS_MAX_AUDIO_LENGTH', '360'))
JETSON_CHUNK_MAX_CHARS = 600


class TTSUnavailableError(RuntimeError):
    """Raised when the workstation TTS cannot be reached or fails."""


def tts_available() -> bool:
    """Whether at least one configured local TTS route exists."""
    return HELPER.is_file() or bool(JETSON_HOST and JETSON_HARNESS)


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


def _build_jetson_remote_command(model: str, name: str) -> list[str]:
    """Build a shell-safe SSH command; narration is supplied through stdin."""
    remote_code = (
        'import subprocess,sys; '
        'model,name,maxlen=sys.argv[1:]; '
        'text=sys.stdin.read(); '
        f'raise SystemExit(subprocess.run([{json.dumps(JETSON_HARNESS)}, model, text, name, maxlen], check=False).returncode)'
    )
    remote_command = ' '.join([
        'python3',
        '-c',
        shlex.quote(remote_code),
        shlex.quote(model),
        shlex.quote(name),
        shlex.quote(str(JETSON_MAX_AUDIO_LENGTH)),
    ])
    return [
        'ssh',
        '-T',
        '-o',
        'BatchMode=yes',
        '-o',
        'ConnectTimeout=8',
        JETSON_HOST,
        remote_command,
    ]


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
    return [
        'ssh',
        '-T',
        '-o',
        'BatchMode=yes',
        '-o',
        'ConnectTimeout=8',
        JETSON_HOST,
        remote_command,
    ]


def _validate_wav(path: Path) -> dict[str, object]:
    """Read and validate the PCM WAV returned by a TTS engine."""
    with wave.open(str(path), 'rb') as wav_file:
        channels = wav_file.getnchannels()
        sample_rate = wav_file.getframerate()
        frames = wav_file.getnframes()
        sample_width = wav_file.getsampwidth()
        compression = wav_file.getcomptype()
    if channels < 1 or sample_rate < 1 or frames < 1 or sample_width < 1 or compression != 'NONE':
        raise ValueError(f'Invalid WAV metadata: {path}')
    return {
        'channels': channels,
        'sample_rate': sample_rate,
        'frames': frames,
        'sample_width_bytes': sample_width,
        'duration_seconds': round(frames / sample_rate, 2),
        'bytes': path.stat().st_size,
    }


def _concat_wavs(inputs: list[Path], output: Path) -> dict[str, object]:
    """Concatenate compatible PCM WAV chunks atomically."""
    if not inputs:
        raise ValueError('No WAV chunks to concatenate')
    params = None
    frames: list[bytes] = []
    for path in inputs:
        with wave.open(str(path), 'rb') as wav_file:
            current = (
                wav_file.getnchannels(),
                wav_file.getsampwidth(),
                wav_file.getframerate(),
                wav_file.getcomptype(),
            )
            if params is None:
                params = current
            elif current != params:
                raise ValueError(f'Incompatible WAV metadata: {path}')
            frames.append(wav_file.readframes(wav_file.getnframes()))
    assert params is not None
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(f'.{output.name}.{uuid.uuid4().hex}.part')
    try:
        with wave.open(str(partial), 'wb') as wav_file:
            wav_file.setnchannels(params[0])
            wav_file.setsampwidth(params[1])
            wav_file.setframerate(params[2])
            wav_file.writeframes(b''.join(frames))
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    return _validate_wav(output)


def _generate_jetson_chunk(text: str, model: str, name: str, output: Path, timeout: int) -> dict[str, object]:
    """Run one bounded chunk through the live Jetson harness and copy it back."""
    remote_wav = f'{JETSON_OUTPUT_DIR}/{name}.wav'
    try:
        try:
            generation = subprocess.run(
                _build_jetson_remote_command(model, name),
                input=text,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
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

        copy = subprocess.run(
            [
                'scp',
                '-q',
                '-o',
                'BatchMode=yes',
                '-o',
                'ConnectTimeout=8',
                f'{JETSON_HOST}:{remote_wav}',
                str(output),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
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
            subprocess.run(
                _build_jetson_cleanup_command(name),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


def _generate_jetson_speech(text: str, output: Path, model: str, timeout: int) -> dict[str, object]:
    """Generate a long script as bounded chunks on the Jetson and join them."""
    chunks = _split_jetson_text(text)
    if not chunks:
        raise TTSUnavailableError('TTS text is empty')
    output.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryDirectory(prefix='aks-jetson-tts-') as temp_dir:
        chunk_paths: list[Path] = []
        for index, chunk in enumerate(chunks, 1):
            remaining = int(deadline - time.monotonic())
            if remaining < 30:
                raise TTSUnavailableError(
                    f'Jetson TTS exceeded the {timeout}s total timeout'
                )
            name = f'aks-tts-{uuid.uuid4().hex}'
            chunk_path = Path(temp_dir) / f'chunk-{index:03d}.wav'
            _generate_jetson_chunk(chunk, model, name, chunk_path, remaining)
            chunk_paths.append(chunk_path)
        metadata = _concat_wavs(chunk_paths, output)
    return {
        'duration_seconds': metadata['duration_seconds'],
        'bytes': metadata['bytes'],
        'model': model,
        'host': JETSON_HOST,
    }


def generate_speech(
    text: str,
    output: Path,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    timeout: int = GENERATION_TIMEOUT,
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
    if model in JETSON_MODELS:
        return _generate_jetson_speech(text, output, model, timeout)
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
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout + 30,
        )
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

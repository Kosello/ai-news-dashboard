"""Bounded YouTube search discovery for the AI Knowledge Space.

The channel RSS fetcher is the stable baseline. This module adds metadata-only
searches driven by the user's learned interests and a few high-signal seed
queries. It never downloads video or audio; candidates enter the normal Hermes
moderation queue before they can become stories.
"""

import datetime as dt
import importlib.util
import json
import re
import shutil
import subprocess
import sys

from brain.models import Interest

DEFAULT_SEED_QUERIES = (
    'local AI 3D animation',
    'AI motion capture Blender',
    'ComfyUI 3D character workflow',
    'open source AI video generation',
    'AI character animation tutorial',
    'NVIDIA AI 3D tools',
)
DEFAULT_MAX_QUERIES = 6
DEFAULT_RESULTS_PER_QUERY = 5
DEFAULT_TIMEOUT_SECONDS = 45
MAX_RESULTS_PER_QUERY = 25
VIDEO_ID_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')


def _clean_query(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def build_queries(max_queries=DEFAULT_MAX_QUERIES):
    """Build a deterministic, bounded query list from interests and seed topics."""
    try:
        max_queries = max(0, int(max_queries))
    except (TypeError, ValueError):
        max_queries = DEFAULT_MAX_QUERIES
    if not max_queries:
        return []

    queries = []
    seen = set()

    def add(query):
        query = _clean_query(query)
        key = query.casefold()
        if query and key not in seen and len(queries) < max_queries:
            seen.add(key)
            queries.append(query)

    # Reserve half of the budget for explicit topical discovery. The remaining
    # slots stay broad enough to discover useful creators the profile has not
    # encountered yet.
    interest_slots = max_queries // 2
    try:
        interests = list(Interest.objects.filter(weight__gte=1.0).order_by('-weight', 'keyword'))
    except Exception:  # noqa: BLE001 — discovery must not break if the DB is unavailable
        interests = []
    for interest in interests[:interest_slots]:
        add(f'{interest.keyword} AI tutorial')

    for seed in DEFAULT_SEED_QUERIES:
        add(seed)
        if len(queries) >= max_queries:
            break

    # If max_queries is odd or the profile has fewer topics, fill any remaining
    # slots from interests that were not used in the reserved section.
    for interest in interests[interest_slots:]:
        add(f'{interest.keyword} AI tutorial')
        if len(queries) >= max_queries:
            break

    return queries


def parse_search_payload(payload):
    """Convert one yt-dlp search JSON payload into dashboard item dictionaries."""
    items = []
    seen = set()
    for entry in (payload or {}).get('entries') or []:
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get('id') or '').strip()
        title = _clean_query(entry.get('title'))
        if not VIDEO_ID_RE.fullmatch(video_id) or not title:
            continue

        url = f'https://www.youtube.com/watch?v={video_id}'
        if url in seen:
            continue
        seen.add(url)

        timestamp = entry.get('release_timestamp') or entry.get('timestamp')
        published_at = None
        if timestamp is not None:
            try:
                published_at = dt.datetime.fromtimestamp(float(timestamp), tz=dt.timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                published_at = None

        items.append({
            'url': url,
            'title': title[:500],
            'text': _clean_query(entry.get('description') or '')[:2000],
            'author': _clean_query(entry.get('channel') or entry.get('uploader') or '')[:200],
            'published_at': published_at,
            'video_id': video_id,
        })
    return items


def search_youtube(query, limit=DEFAULT_RESULTS_PER_QUERY, timeout=DEFAULT_TIMEOUT_SECONDS):
    """Run one safe metadata-only yt-dlp search.

    Returns ``(items, error)`` so one failed query does not kill the ingest run.
    """
    try:
        limit = max(1, min(int(limit), MAX_RESULTS_PER_QUERY))
    except (TypeError, ValueError):
        limit = DEFAULT_RESULTS_PER_QUERY
    query = _clean_query(query)
    if not query:
        return [], 'empty query'

    if importlib.util.find_spec('yt_dlp'):
        command = [sys.executable, '-m', 'yt_dlp']
    else:
        executable = shutil.which('yt-dlp')
        command = [executable] if executable else ['yt-dlp']
    command.extend([
        '--flat-playlist',
        '--dump-single-json',
        '--skip-download',
        '--no-warnings',
        '--extractor-args',
        'youtube:player_client=android',
        f'ytsearch{limit}:{query}',
    ])
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], str(exc)

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or f'exit code {result.returncode}').strip()
        return [], detail[:500]

    try:
        payload = json.loads(result.stdout or '{}')
    except json.JSONDecodeError as exc:
        return [], f'invalid yt-dlp JSON: {exc}'
    return parse_search_payload(payload), None


def fetch_youtube_discovery(max_queries=DEFAULT_MAX_QUERIES, results_per_query=DEFAULT_RESULTS_PER_QUERY):
    """Search all configured topic queries and return items plus isolated errors."""
    items = []
    errors = []
    seen = set()
    for query in build_queries(max_queries=max_queries):
        found, error = search_youtube(query, limit=results_per_query)
        if error:
            errors.append(f'youtube_search [{query}]: {error}')
            continue
        for item in found:
            if item['url'] in seen:
                continue
            seen.add(item['url'])
            items.append({'source': 'youtube', **item})
    return items, errors

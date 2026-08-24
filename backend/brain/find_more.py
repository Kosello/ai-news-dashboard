"""Active 'find more like this': targeted searches for stories similar to a liked one.

Triggered by the ◈ Find more button on a liked post. Searches the story's
keywords against arXiv (papers) and Reddit (search across the 8 subreddits the
dashboard already watches), then feeds results through the normal pipeline:
new Signals go into the Hermes moderation queue — nothing bypasses it.
"""

import logging
import re
import time
import urllib.parse

import requests

from brain.models import Signal, Story
from brain.taste import story_keywords
from ingest.fetchers import content_hash

logger = logging.getLogger(__name__)

SEARCH_LIMIT = 3  # max new signals per source
SUBREDDITS = [
    'LocalLLaMA', 'MachineLearning', 'artificial', 'OpenAI', 'ClaudeAI',
    'StableDiffusion', 'singularity', 'artificialintelligence',
]
REQUEST_TIMEOUT = 15


def _arxiv_query(keywords):
    """arXiv API query: OR across keywords, title/abstract fields."""
    terms = ' OR '.join(f'abs:"{k}"' for k in keywords[:3])
    return terms or ''


def _search_arxiv(keywords):
    """Latest matching papers via the arXiv API."""
    query = _arxiv_query(keywords)
    if not query:
        return []
    url = (
        'https://export.arxiv.org/api/query?'
        f'search_query={urllib.parse.quote(query)}&sortBy=submittedDate&sortOrder=descending&max_results=5'
    )
    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT, headers={'User-Agent': 'ai-news-dashboard/1.0'})
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning('Find-more arXiv failed: %s', exc)
        return []

    import xml.etree.ElementTree as ET
    ns = {'atom': 'http://www.w3.org/2005/Atom'}
    items = []
    try:
        root = ET.fromstring(response.text)
        for entry in root.findall('atom:entry', ns):
            title = re.sub(r'\s+', ' ', (entry.findtext('atom:title', '', ns) or '')).strip()
            link = entry.findtext('atom:id', '', ns) or ''
            summary = re.sub(r'\s+', ' ', (entry.findtext('atom:summary', '', ns) or '')).strip()
            published = entry.findtext('atom:published', '', ns) or ''
            if title and link:
                items.append({
                    'source': 'arxiv',
                    'url': link,
                    'title': title[:500],
                    'text': summary[:3000],
                    'author': 'arXiv',
                    'published_at': published,
                })
    except ET.ParseError as exc:
        logger.warning('Find-more arXiv parse failed: %s', exc)
    return items[:SEARCH_LIMIT]


def _search_reddit(keywords):
    """Reddit search across the watched subreddits via the JSON API."""
    query = ' '.join(keywords[:4])
    items = []
    wall_seen = False
    for subreddit in SUBREDDITS:
        url = (
            f'https://www.reddit.com/r/{subreddit}/search.json?'
            f'q={urllib.parse.quote(query)}&restrict_sr=1&sort=new&t=week&limit=3'
        )
        try:
            response = requests.get(
                url, timeout=REQUEST_TIMEOUT,
                headers={'User-Agent': 'ai-knowledge-space/0.1 (personal dashboard)'},
            )
            if response.status_code == 429:
                time.sleep(1)
                continue
            response.raise_for_status()
            # Reddit sometimes answers with an HTML wall instead of JSON —
            # detect it once and stop hammering the remaining subreddits.
            if 'json' not in response.headers.get('Content-Type', ''):
                if not wall_seen:
                    logger.warning('Find-more Reddit: HTML wall (blocked), skipping subreddit search')
                    wall_seen = True
                continue
        except requests.RequestException as exc:
            logger.warning('Find-more Reddit failed for r/%s: %s', subreddit, exc)
            continue
        try:
            for child in response.json().get('data', {}).get('children', []):
                data = child.get('data', {})
                if data.get('stickied') or data.get('over_18'):
                    continue
                permalink = data.get('permalink', '')
                title = (data.get('title') or '').strip()
                if not title or not permalink:
                    continue
                items.append({
                    'source': 'reddit',
                    'url': f'https://www.reddit.com{permalink}',
                    'title': title[:500],
                    'text': (data.get('selftext') or '')[:3000],
                    'author': data.get('author', ''),
                    'published_at': None,
                })
        except (ValueError, TypeError) as exc:
            logger.warning('Find-more Reddit parse failed for r/%s: %s', subreddit, exc)
        if len(items) >= SEARCH_LIMIT * 2:
            break
    return items[:SEARCH_LIMIT]


def find_more(story):
    """Search for similar items and queue them for moderation.

    Returns {'queued': n, 'sources': [...]}.
    """
    keywords = story_keywords(story)
    if not keywords:
        return {'queued': 0, 'sources': []}

    candidates = _search_arxiv(keywords) + _search_reddit(keywords)
    queued = 0
    sources = set()

    for item in candidates:
        if not item.get('url'):
            continue
        _, created = Signal.objects.get_or_create(
            url=item['url'],
            defaults={
                'source': item['source'],
                'title': item['title'],
                'text': item.get('text', ''),
                'author': item.get('author', ''),
                'published_at': item.get('published_at') or None,
                'content_hash': content_hash(item['url'], item['title']),
                'moderation': Signal.Moderation.PENDING,
            },
        )
        if created:
            queued += 1
            sources.add(item['source'])

    return {'queued': queued, 'sources': sorted(sources)}

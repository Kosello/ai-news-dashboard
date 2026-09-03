"""User-triggered "go hunting": search the web for interesting new AI things.

Triggered by the GO HUNTING button. Searches DuckDuckGo (web, no key),
arXiv (papers), Reddit (watched subreddits), and Hacker News (Algolia API,
no key) for fresh AI items, then creates `spotted` pending Signals that flow
through the normal moderation pipeline with a permissive rubric (approve
unless clearly irrelevant/duplicate/low-quality — never auto-approve).

Nothing bypasses moderation: every spotted Signal is inserted as `pending`
and must be approved by the model worker before it becomes a Story.
"""

import logging
import re
import time
import urllib.parse

import requests

from brain.models import Signal
from ingest.fetchers import content_hash

logger = logging.getLogger(__name__)

# Max new signals per source per hunt.
SEARCH_LIMIT = 4
# Max total new signals per hunt.
TOTAL_LIMIT = 12
REQUEST_TIMEOUT = 15
USER_AGENT = 'ai-knowledge-space/0.1 (personal research dashboard)'

SUBREDDITS = [
    'LocalLLaMA', 'MachineLearning', 'artificial', 'OpenAI', 'ClaudeAI',
    'StableDiffusion', 'singularity', 'artificialintelligence',
]

# Default hunt queries when the user does not supply one.
DEFAULT_QUERIES = [
    'new AI model release',
    'AI research breakthrough',
    'new AI tool launch',
    'AI agent news',
]


def _ddg_search(query, limit=SEARCH_LIMIT):
    """DuckDuckGo HTML search (no API key). Returns list of item dicts."""
    url = 'https://html.duckduckgo.com/html/'
    params = {'q': query, 'kl': 'us-en'}
    items = []
    try:
        response = requests.get(
            url, params=params, timeout=REQUEST_TIMEOUT,
            headers={'User-Agent': USER_AGENT},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning('Hunt DDG failed: %s', exc)
        return items
    # Parse the HTML result links: <a class="result__a" href="...">title</a>
    for m in re.finditer(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        response.text,
    ):
        href, title_html = m.group(1), m.group(2)
        title = re.sub(r'<[^>]+>', '', title_html)
        title = re.sub(r'\s+', ' ', title).strip()
        # DDG wraps the real URL in a redirect param.
        real = re.search(r'uddg=([^&]+)', href)
        url = urllib.parse.unquote(real.group(1)) if real else href
        if not title or not url:
            continue
        items.append({
            'source': 'rss',  # web results are treated as generic web items
            'url': url,
            'title': title[:500],
            'text': '',
            'author': '',
            'published_at': None,
        })
        if len(items) >= limit:
            break
    return items


def _arxiv_search(query, limit=SEARCH_LIMIT):
    """arXiv API search for the query terms."""
    terms = ' OR '.join(f'abs:"{k}"' for k in query.split()[:3])
    if not terms:
        return []
    url = (
        'https://export.arxiv.org/api/query?'
        f'search_query={urllib.parse.quote(terms)}'
        '&sortBy=submittedDate&sortOrder=descending'
        f'&max_results={limit}'
    )
    items = []
    try:
        response = requests.get(
            url, timeout=REQUEST_TIMEOUT,
            headers={'User-Agent': USER_AGENT},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning('Hunt arXiv failed: %s', exc)
        return items
    import xml.etree.ElementTree as ET
    ns = {'atom': 'http://www.w3.org/2005/Atom'}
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
        logger.warning('Hunt arXiv parse failed: %s', exc)
    return items[:limit]


def _reddit_search(query, limit=SEARCH_LIMIT):
    """Reddit search across watched subreddits via the JSON API."""
    q = ' '.join(query.split()[:4])
    items = []
    wall_seen = False
    for subreddit in SUBREDDITS:
        url = (
            f'https://www.reddit.com/r/{subreddit}/search.json?'
            f'q={urllib.parse.quote(q)}&restrict_sr=1&sort=new&t=week&limit=3'
        )
        try:
            response = requests.get(
                url, timeout=REQUEST_TIMEOUT,
                headers={'User-Agent': USER_AGENT},
            )
            if response.status_code == 429:
                time.sleep(1)
                continue
            response.raise_for_status()
            if 'json' not in response.headers.get('Content-Type', ''):
                if not wall_seen:
                    logger.warning('Hunt Reddit: HTML wall (blocked), skipping')
                    wall_seen = True
                continue
        except requests.RequestException as exc:
            logger.warning('Hunt Reddit failed for r/%s: %s', subreddit, exc)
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
            logger.warning('Hunt Reddit parse failed for r/%s: %s', subreddit, exc)
        if len(items) >= limit:
            break
    return items[:limit]


def _hn_search(query, limit=SEARCH_LIMIT):
    """Hacker News search via the Algolia API (no key)."""
    url = 'https://hn.algolia.com/api/v1/search'
    params = {
        'query': query,
        'tags': 'story',
        'hitsPerPage': limit,
    }
    items = []
    try:
        response = requests.get(
            url, params=params, timeout=REQUEST_TIMEOUT,
            headers={'User-Agent': USER_AGENT},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning('Hunt HN failed: %s', exc)
        return items
    try:
        for hit in response.json().get('hits', []):
            title = (hit.get('title') or '').strip()
            url = hit.get('url') or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
            if not title:
                continue
            items.append({
                'source': 'hacker_news',
                'url': url,
                'title': title[:500],
                'text': (hit.get('story_text') or '')[:3000],
                'author': hit.get('author', ''),
                'published_at': None,
            })
    except (ValueError, TypeError) as exc:
        logger.warning('Hunt HN parse failed: %s', exc)
    return items[:limit]


def _search_all(query):
    """Run all four sources for one query, deduped by URL."""
    candidates = (
        _ddg_search(query)
        + _arxiv_search(query)
        + _reddit_search(query)
        + _hn_search(query)
    )
    seen = set()
    unique = []
    for item in candidates:
        if not item.get('url'):
            continue
        if item['url'] in seen:
            continue
        seen.add(item['url'])
        unique.append(item)
    return unique


def run_hunt(query=''):
    """Search for interesting new AI things and queue them for moderation.

    Returns {'queued': n, 'sources': [...], 'query': q}.
    """
    queries = [query.strip()] if query and query.strip() else DEFAULT_QUERIES
    queued = 0
    sources = set()
    seen_urls = set()

    for q in queries:
        if queued >= TOTAL_LIMIT:
            break
        for item in _search_all(q):
            if queued >= TOTAL_LIMIT:
                break
            if not item.get('url') or item['url'] in seen_urls:
                continue
            seen_urls.add(item['url'])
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
                    'spotted': True,
                },
            )
            if created:
                queued += 1
                sources.add(item['source'])

    logger.info('Hunt done (query=%r): %d queued from %s', query, queued, sorted(sources))
    return {'queued': queued, 'sources': sorted(sources), 'query': query}

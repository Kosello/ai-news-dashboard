"""Source fetchers for the AI Knowledge Space.

Each fetcher is isolated: one failing source never breaks the cycle.
All fetchers return a list of dicts:
    {url, title, text, author, published_at}
"""

import datetime as dt
import hashlib
import re
import time

import feedparser
import requests

from django.utils import timezone

USER_AGENT = 'ai-knowledge-space/0.1 (personal research dashboard)'
TIMEOUT = 20


def content_hash(url, title):
    """Cheap dedupe key: normalized title + url host."""
    normalized = re.sub(r'[^a-z0-9]+', ' ', title.lower()).strip()
    host = re.sub(r'^www\.', '', url.split('/')[2] if '//' in url else url)
    return hashlib.sha256(f'{normalized}|{host}'.encode()).hexdigest()


def _get(url, params=None, headers=None):
    response = requests.get(
        url,
        params=params,
        headers={'User-Agent': USER_AGENT, **(headers or {})},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response


# ── arXiv ────────────────────────────────────────────────────

ARXIV_QUERY = (
    'cat:cs.AI OR cat:cs.LG OR cat:cs.CL '
    'AND (abs:LLM OR abs:language+model OR abs:agent OR abs:diffusion OR abs:reasoning)'
)


def fetch_arxiv(max_items=15):
    """Latest AI papers from the arXiv API (Atom feed). Retries with backoff on 429."""
    for attempt in range(3):
        try:
            response = _get(
                'https://export.arxiv.org/api/query',
                params={
                    'search_query': ARXIV_QUERY,
                    'sortBy': 'submittedDate',
                    'sortOrder': 'descending',
                    'max_results': max_items,
                },
            )
            break
        except requests.RequestException:
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise
    feed = feedparser.parse(response.content)
    items = []
    for entry in feed.entries:
        published = None
        if entry.get('published'):
            try:
                published = dt.datetime.fromisoformat(entry.published.replace('Z', '+00:00'))
            except ValueError:
                published = None
        items.append({
            'url': entry.get('id', ''),
            'title': re.sub(r'\s+', ' ', entry.get('title', '')).strip(),
            'text': re.sub(r'\s+', ' ', entry.get('summary', '')).strip()[:2000],
            'author': ', '.join(a.get('name', '') for a in entry.get('authors', []))[:200],
            'published_at': published,
        })
    return items


# ── Hacker News ──────────────────────────────────────────────

def fetch_hacker_news(max_items=15):
    """Top stories from the official HN Firebase API."""
    top_ids = _get('https://hacker-news.firebaseio.com/v0/topstories.json').json()[:max_items]
    items = []
    for story_id in top_ids:
        try:
            story = _get(f'https://hacker-news.firebaseio.com/v0/item/{story_id}.json').json()
        except requests.RequestException:
            continue
        if not story or story.get('type') != 'story' or not story.get('url'):
            continue
        items.append({
            'url': story['url'],
            'title': story.get('title', ''),
            'text': story.get('text', '') or '',
            'author': story.get('by', ''),
            'published_at': dt.datetime.fromtimestamp(story.get('time', 0), tz=dt.timezone.utc),
        })
    return items


# ── RSS feeds ─────────────────────────────────────────────────

RSS_FEEDS = [
    # ── First-party labs (highest signal) ──────────────────
    ('https://openai.com/news/rss.xml', 'OpenAI'),
    ('https://huggingface.co/blog/feed.xml', 'Hugging Face'),
    ('https://deepmind.google/blog/rss.xml', 'DeepMind'),
    ('https://blog.research.google/feeds/posts/default', 'Google Research'),
    ('https://www.microsoft.com/en-us/research/feed/', 'Microsoft Research'),
    # ── Expert analysis (the people engineers read) ────────
    ('https://simonwillison.net/atom/everything/', 'Simon Willison'),
    ('https://importai.substack.com/feed', 'Import AI'),
    ('https://thegradient.ai/feed', 'The Gradient'),
    ('https://lastweekin.ai/feed', 'Last Week in AI'),
    ('https://magazine.sebastianraschka.com/feed', 'Ahead of AI'),
    # ── Quality news ───────────────────────────────────────
    ('https://www.theverge.com/rss/ai-artificial-intelligence/index.xml', 'The Verge'),
    ('https://www.technologyreview.com/topic/artificial-intelligence/feed/', 'MIT Tech Review'),
    ('https://www.marktechpost.com/feed/', 'MarkTechPost'),
    ('https://www.wired.com/feed/tag/ai/latest/rss', 'Wired'),
    ('https://arstechnica.com/tag/ai/feed/', 'Ars Technica'),
    ('https://www.ft.com/artificial-intelligence?format=rss', 'Financial Times'),
    # ── Research & science ─────────────────────────────────
    ('https://www.nature.com/natmachintell.rss', 'Nature Machine Intelligence'),
    ('https://www.quantamagazine.org/feed/', 'Quanta Magazine'),
    # ── Community / alignment ──────────────────────────────
    ('https://www.lesswrong.com/feed.xml', 'LessWrong'),
    ('https://www.alignmentforum.org/feed.xml', 'Alignment Forum'),
]


def fetch_rss(max_items=10):
    """Latest AI posts from curated RSS feeds."""
    items = []
    for feed_url, feed_name in RSS_FEEDS:
        try:
            feed = feedparser.parse(_get(feed_url).content)
        except requests.RequestException:
            continue
        for entry in feed.entries[:max_items]:
            published = None
            if entry.get('published_parsed'):
                published = dt.datetime(*entry.published_parsed[:6], tzinfo=dt.timezone.utc)
            items.append({
                'url': entry.get('link', ''),
                'title': re.sub(r'\s+', ' ', entry.get('title', '')).strip(),
                'text': re.sub(r'\s+', ' ', entry.get('summary', '')).strip()[:2000],
                'author': feed_name,
                'published_at': published,
            })
    return items


# ── Reddit ───────────────────────────────────────────────────

def fetch_reddit(max_items=15):
    """Top posts from AI subreddits via the public JSON API."""
    subreddits = ['LocalLLaMA', 'MachineLearning', 'artificial', 'OpenAI', 'Anthropic', 'LLMDevs', 'StableDiffusion', 'OpenSourceAI']
    items = []
    for sub in subreddits:
        try:
            response = _get(
                f'https://www.reddit.com/r/{sub}/top.json',
                params={'t': 'day', 'limit': max_items // len(subreddits) + 2},
                headers={'User-Agent': 'ai-knowledge-space/0.1 (personal dashboard)'},
            )
            data = response.json()
        except (requests.RequestException, ValueError):
            continue
        for child in data.get('data', {}).get('children', []):
            post = child.get('data', {})
            if not post.get('url'):
                continue
            items.append({
                'url': f"https://www.reddit.com{post.get('permalink', '')}",
                'title': post.get('title', ''),
                'text': post.get('selftext', '')[:2000],
                'author': f"r/{sub}",
                'published_at': dt.datetime.fromtimestamp(post.get('created_utc', 0), tz=dt.timezone.utc),
            })
    return items[:max_items]


# ── YouTube ─────────────────────────────────────────────────

# AI-focused channels (channel_id → display name). No API key needed —
# YouTube's public channel RSS feeds work keyless.
YOUTUBE_CHANNELS = [
    # ── AI explainers & research (verified live) ───────────
    ('UCbfYPyITQ-7l4upoX8nvctg', 'Two Minute Papers'),
    ('UCNJ1Ymd5yFuUPtn21xtRbbw', 'AI Explained'),
    ('UCZHmQk67mSJgfCCTn7xBfew', 'Yannic Kilcher'),
    ('UCYO_jab_esuFRV4b17AJtAw', '3Blue1Brown'),
    # ── AI news & commentary ────────────────────────────────
    ('UCKelCK4ZaO6HeEI1KQjqzWA', 'AI Breakdown'),
    ('UCawZsQWqfGSbCI5yjkdVkTA', 'Matthew Berman'),
    ('UC2WmuBuFq6gL08QYG-JjXKw', 'WorldofAI'),
    ('UC5l7RouTQ60oUjLjt1Nh-UQ', 'AI Revolution'),
    ('UCIgnGlGkVRhd4qNFcEwLL4A', 'AI Search'),
    # ── Deep technical ─────────────────────────────────────
    ('UCXUPKJO5MZQN11PqgIvyuvQ', 'Andrej Karpathy'),
    ('UCMLtBahI5DMrt0NPvDSoIRQ', 'Machine Learning Street Talk'),
    ('UCJIfeSCssxSC_Dhc5s7woww', 'Lex Clips'),
    # ── Tools & tutorials ──────────────────────────────────
    ('UCWZwfV3ICOt3uEPpW6hYK4g', 'AI Tutorials'),
    ('UCRGb8yCnI5-upL3hT4oiOZw', 'PixelArtistry'),
]


def fetch_youtube(max_items=8):
    """Latest videos from curated AI channels via public RSS feeds."""
    items = []
    for channel_id, channel_name in YOUTUBE_CHANNELS:
        try:
            feed = feedparser.parse(_get(f'https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}').content)
        except requests.RequestException:
            continue
        for entry in feed.entries[:max_items]:
            video_id = getattr(entry, 'yt_videoid', '')
            if not video_id:
                continue
            published = None
            if entry.get('published_parsed'):
                published = dt.datetime(*entry.published_parsed[:6], tzinfo=dt.timezone.utc)
            items.append({
                'url': f'https://www.youtube.com/watch?v={video_id}',
                'title': re.sub(r'\s+', ' ', entry.get('title', '')).strip(),
                'text': re.sub(r'\s+', ' ', entry.get('summary', '')).strip()[:2000],
                'author': channel_name,
                'published_at': published,
                'video_id': video_id,
            })
    return items


# ── Registry ──────────────────────────────────────────────────

FETCHERS = {
    'arxiv': fetch_arxiv,
    'hacker_news': fetch_hacker_news,
    'rss': fetch_rss,
    'reddit': fetch_reddit,
    'youtube': fetch_youtube,
}


def fetch_all(
    include_youtube=True,
    blacklist=None,
    *,
    include_youtube_search=True,
    youtube_search_max_queries=6,
    youtube_search_results_per_query=5,
):
    """Run every fetcher; return (items, errors). One failure never kills the rest.

    Args:
        include_youtube: skip all YouTube fetchers if False.
        include_youtube_search: skip interest-driven YouTube search if False.
        youtube_search_max_queries: maximum topic searches per ingest cycle.
        youtube_search_results_per_query: maximum results returned per query.
        blacklist: set of source names to skip (e.g. {'The Decoder', 'Ars Technica'}).
    """
    blacklist = blacklist or set()
    items = []
    errors = []
    for name, fetcher in FETCHERS.items():
        if name == 'youtube' and not include_youtube:
            continue
        try:
            fetched = fetcher()
            # Filter out blacklisted sources by author/feed name
            if blacklist:
                fetched = [item for item in fetched if item.get('author', '') not in blacklist]
            items.extend({'source': name, **item} for item in fetched)
        except Exception as exc:  # noqa: BLE001 — isolation by design
            errors.append(f'{name}: {exc}')

    if include_youtube and include_youtube_search:
        try:
            from ingest.youtube_discovery import fetch_youtube_discovery
            discovered, discovery_errors = fetch_youtube_discovery(
                max_queries=youtube_search_max_queries,
                results_per_query=youtube_search_results_per_query,
            )
            if blacklist:
                discovered = [item for item in discovered if item.get('author', '') not in blacklist]
            items.extend(discovered)
            errors.extend(discovery_errors)
        except Exception as exc:  # noqa: BLE001 — discovery must not kill the cycle
            errors.append(f'youtube_search: {exc}')
    return items, errors

# AI Knowledge Space — backend

Django brain backend: ingestion → dedupe → classify → summarize → rank → API.

## Stack

- Python 3.13 (venv in `.venv`, created with Homebrew python3.13)
- Django 6.1 + Django REST Framework 3.18
- SQLite (prototype; swap to PostgreSQL later)
- Brain: Pi Hermes/Codex bridge at `https://10.8.0.1/hermes-brain/v1`
  (primary `gpt-5.6-luna`, maximum supported reasoning), with ordered
  fallbacks to Ollama Cloud DeepSeek Flash and OpenRouter Luna

## Setup

```bash
cd backend
/opt/homebrew/bin/python3.13 -m venv .venv
env -u PYTHONPATH .venv/bin/pip install -r requirements.txt
env -u PYTHONPATH .venv/bin/python manage.py migrate
```

**Important:** always prefix project Python commands with `env -u PYTHONPATH`
— the Hermes agent venv shadows the project venv otherwise.

## API key / bridge credentials

The dashboard stores only a dedicated bridge bearer token in
`~/.hermes/pi-hermes-bridge.env` and the public Caddy internal CA at
`~/.hermes/pi-caddy-root.crt`. Codex OAuth, Ollama Cloud, and OpenRouter
credentials stay on the Pi and are never committed or copied into the project.

## Run

```bash
# API server (port 8000)
env -u PYTHONPATH .venv/bin/python manage.py runserver 127.0.0.1:8000

# One ingestion cycle (fetch → dedupe → classify → summarize)
env -u PYTHONPATH .venv/bin/python manage.py ingest
```

The Vite dev server proxies `/api` → `127.0.0.1:8000` (see `../vite.config.js`).

## API

- `GET /api/stories/?category=&q=&trend=` — feed, sorted by signal score
- `GET /api/stories/<id>/` — drawer detail
- `GET/POST /api/settings/` — moderation/source settings plus curation model and fallback routing
- Curation settings manage non-secret provider/model options; credentials stay on the Pi
- Admin: `/admin/` (Signal, Story, IngestRun, Setting, CurationRouteOption)

## Moderation (Hermes — always on)

Every new signal is held as `pending`; Hermes reviews and approves/rejects.
The development handoff is durable and does not execute a Hermes binary from
inside the NAS container:

- `python manage.py pending_signals [--as-json]` — inspect the queue
- `python manage.py claim_pending_signals --limit N --as-json` — claim a bounded batch
- `python manage.py moderate <id> approve|reject [--moderator NAME]` — manual decision
- `python manage.py moderate_batch --claim-token TOKEN` — apply one complete batch
- `python manage.py release_moderation_claim --claim-token TOKEN` — release a failed claim
- ingestion creates a `ModerationDispatch`; the development content worker
  sends a signed HMAC V2 event to the Pi Hermes webhook
- Hermes receives only a development event and claims Signals through the
  fixed dispatcher script; the route is shadow-only until the proposed policy
  is explicitly approved
- the approved model lane is `deepseek-v4-flash:0731` / `ollama-cloud`; it is
  invoked with no tools for JSON-only moderation decisions

Approval is intentionally fast: it queues Story publication instead of
running classification, summarization, or deep research inline. The
`content-worker` service performs those durable follow-up jobs.

## Deep research

Every usable Story approved by Hermes gets a lower-priority deep research pass.
Research does not block Story publication or briefing selection:

1. **Fetch full content** — trafilatura extracts the full article text, or
   youtube-transcript-api fetches the video transcript (no API key needed).
2. **Source image** — real pictures from the article, not AI:
   - og:image / twitter:image meta tags (the article's hero image)
   - in-article `<img>` tags (content images)
   - YouTube thumbnails (i.ytimg.com) for video stories
   The best candidate is downloaded, center-cropped to 16:9, resized to
   640×360, and saved to `media/thumbs/story-<id>.jpg`. Provenance is
   recorded in the research report (`image: {source, url}`).
   If no source image exists, the story stays thumbnail-less and the
   `pending_thumbs` → Hermes → gpt-image-2 fallback generates one
   (topic-specific prompts, no text/watermarks).
3. **Brain analysis** — DeepSeek V4 Flash reads the full text and produces:
   - `key_facts` — 3-6 concrete facts with source attribution
   - `analysis` — what it means, who it affects, why it matters
   - `implications` — what to watch for next
   - `confidence` — 0..1
4. **Stored** as JSON on the story (`research_report`), exposed via the API
   as `research`, rendered in the drawer as the DEEP RESEARCH section.

## Voice summaries (implemented Aug 2026)

Daily spoken briefings are generated on the Jetson through its installed
TensorRT custom-voice engines. The daily default is `ella-v1-06b`; the tested
alternate is `kate-v1-06b`. Per-story briefs still use the existing RTX
workstation path by default, and the Jetson/PC model can be selected explicitly.

- **Daily briefing** — brain-written spoken digest of the newest four stories,
  preferring the current local day and falling back only to the previous 48
  hours. The script targets two to three minutes (about 360–420 words), and is
  rendered as bounded Jetson chunks before the WAVs are joined. It is generated
  automatically at 06:30 (cron `AKS Daily Voice Briefing`, script
  `~/.hermes/scripts/aks-voice-summary.sh`) or on demand via the header VOICE
  button / `POST /api/voice/`.
- **Per-story briefs** — short spoken summary per story, generated from the
  drawer ("GENERATE VOICE SUMMARY") via `POST /api/voice/story/<id>/`.
- Storage: `VoiceSummary` model, WAVs in `media/voice/`, served like thumbnails.
- TTS: `brain/tts.py` calls the Jetson harness at
  `/home/kosello/tts-test/scripts/run_tts.sh`, copies the WAV chunks back via
  scp, validates mono 24 kHz PCM, and joins them atomically. The PC helper is
  retained for the existing `higgs`, `kokoro`, `qwen`, `voxcpm`, and `orpheus`
  model names.

## Sources

- arXiv (Atom API), Hacker News (Firebase API), RSS (curated first-party and
  expert feeds), Reddit r/LocalLLaMA, and YouTube.
- YouTube combines public channel RSS (no API key) with bounded, metadata-only
  `yt-dlp` searches driven by boosted interests and high-signal AI seed queries.
  Discovery defaults to 6 queries × 5 results per ingest cycle and uses the
  Android player client argument required by the current YouTube environment.
- Search results are never downloaded and never bypass Hermes moderation. They
  enter the same pending queue as every other signal; approved videos get real
  thumbnails, inline embeds, and transcript-based deep research.
- Toggle YouTube and YouTube discovery independently via the Options panel or
  `GET/POST /api/settings/` (`youtube_enabled`, `youtube_search_enabled`,
  `youtube_search_max_queries`, `youtube_search_results_per_query`).

## Pipeline

1. **Fetch** — each source is isolated; one failure never kills the cycle.
2. **Dedupe** — cheap local title-overlap check first (no token cost), then
   the brain classifies with existing-story context.
3. **Moderate** — auto publishes through the brain; hermes holds Signals
   pending and dispatches a bounded review batch to Hermes.
4. **Publish** — approved Signals enter a durable job for classification,
   Story creation/attachment, and summary generation.
5. **Research** — usable Stories enter a separate lower-priority enrichment job.
6. **Rank** — `signal = importance × exp(-age / half_life)`.

## Thumbnails

- `python manage.py pending_thumbs [--as-json]` — stories missing thumbnails
  with topic-specific gpt-image-2 prompts (motif engine in the command).
- Generate images via Hermes, save as `media/thumbs/story-<id>.jpg`
  (640px wide), then `python manage.py link_thumbs` attaches them.
- YouTube stories skip AI generation — real thumbnails from YouTube.

## Known quirks

- The brain model emits a `reasoning` field that eats the token budget; the
  client retries with a strict no-reasoning prompt and tolerant JSON parsing.
- arXiv rate-limits (429) the heavy query; the fetcher retries with backoff.

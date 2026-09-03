# Signal Desk — Full Dashboard Development Handout

**Project:** AI News Dashboard / Signal Desk  
**Document type:** Product, user, technical, and operations documentation  
**Document date:** 2026-08-25  
**Source of truth:** Current working tree plus verified development checks  
**Development URL:** `http://192.168.1.2:8003/`  
**Production URL:** `http://192.168.1.2:8002/`  
**Production status:** Not modified, restarted, or promoted during this work

---

## 1. Executive summary

Signal Desk is a personal AI intelligence dashboard for turning a noisy stream of AI-related developments into a readable, source-aware briefing.

The product model is:

```text
story / event
    → claims and summary
    → source trail
    → context and related developments
    → personal ranking
    → explicit user feedback
```

The active frontend is a mobile-first reader product. It deliberately does **not** make the former 3D map, HUD, or command-center surface the default experience.

The current dashboard provides:

- a personalized **For You** feed;
- **Explore** search and category filtering;
- a written and audio **Briefing** view;
- a local **Library** for saved stories;
- a **You** view for teaching the interest profile;
- a focused story reader;
- source grouping in an evidence ledger;
- a transparent **Why this story?** explanation;
- reasoned feedback actions that update ranking;
- a persistent audio player shared by daily and story summaries;
- an audio archive and generation controls;
- backend ingestion, moderation, research, ranking, and voice APIs;
- a separate advanced/system backend surface for queue, activity, settings, and diagnostics.

The archive, playback, and on-demand audio-generation portions are implemented. The development path now uses medium reasoning for voice-script composition, the Pi bridge normalizes JSON responses, and the NAS backend reaches the Jetson through a dedicated read-only SSH transport. A real daily briefing generation succeeded in development as `VoiceSummary #9`, producing a valid 134.96-second WAV. The 06:30 automatic scheduler remains a separate follow-up.

---

## 2. Product principles

### 2.1 Reader first

The first useful content is a story briefing, not a graph. Users can open a story, understand the summary, inspect evidence, and decide whether to go deeper.

### 2.2 Progressive disclosure

The dashboard presents information in layers:

1. short feed card;
2. focused story reader;
3. evidence and related developments;
4. ranking explanation and feedback;
5. advanced system activity and raw brain logs.

### 2.3 Source-aware AI

AI-generated content is labeled as synthesis or briefing material. Original sources remain one tap away. The reader does not present a generated summary as if it were the source itself.

### 2.4 Personalization stays visible

The dashboard explains broad ranking signals, matched interests, freshness, and source coverage. Users can teach the feed with explicit feedback or by adding a topic, text, or URL.

### 2.5 Audio is a listening layer, not a separate product

Daily briefings and story summaries use one shared player and one persistent HTML `<audio>` element. Audio remains available while the user changes views.

### 2.6 Production safety

All current feature work targets the isolated development stack at `:8003`. The production stack at `:8002` remains separate. Development data must never be copied back over production without a deliberate promotion process and acceptance review.

---

## 3. Environment and deployment topology

### 3.1 Development

```text
Browser / phone
      |
      v
http://192.168.1.2:8003/
      |
      +-- Vite frontend container :5173
      |       |
      |       +-- /api and /media proxy to backend:8000
      |
      +-- Django backend container :8000
              |
              +-- isolated SQLite database and media
              +-- Pi Hermes/Codex brain bridge
              +-- configured TTS route
```

Development paths on the NAS:

```text
Source:   /mnt/user/appdata/ai-news-dashboard-dev/source
Data:     /mnt/user/appdata/ai-news-dashboard-dev/data
Secrets:  /mnt/user/appdata/ai-news-dashboard-dev/secrets
Compose:  /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev
```

The backend data directory contains the independent development database, media, and generated static files. It is not the production data directory.

### 3.2 Production

```text
Production Compose: /boot/config/plugins/compose.manager/projects/AI-News-Dashboard
Production URL:     http://192.168.1.2:8002/
```

Production is a separate Compose project and was not changed for this Signal Desk work.

### 3.3 Brain boundary

The dashboard does not receive provider API keys or Codex OAuth credentials. The intended security boundary is:

```text
NAS dashboard
    → dedicated bridge authentication material
    → Pi Caddy / WireGuard route
    → Pi loopback-only Hermes/Codex bridge
    → provider credentials remain on Pi
```

Documented bridge values are represented as `[REDACTED]`. The raw bridge remains loopback-only on the Pi at `127.0.0.1:18234`; the dashboard uses the protected Pi route rather than publishing that raw port.

Port `8123` is reserved for Home Assistant and must not be reused.

### 3.4 Phone and WireGuard access

The phone can reach the NAS LAN subnet while WireGuard is active. The development URL is HTTP-only:

```text
http://192.168.1.2:8003/
```

If Telegram's browser opens the URL but Brave does not, enter the full `http://` URL and check for Brave HTTPS upgrades or Brave VPN/Firewall handling. The development server does not currently provide HTTPS on `:8003`.

---

## 4. Navigation and shell

### 4.1 Primary destinations

The active navigation is the same product on mobile and desktop:

| Destination | Purpose | Mobile | Desktop |
|---|---|---:|---:|
| **For You** | Personalized signal feed and daily briefing entry point | Bottom navigation | Left rail |
| **Explore** | Search stories, topics, sources, and categories | Bottom navigation | Left rail |
| **Briefing** | Written/audio daily briefing and chapters | Bottom navigation | Left rail |
| **Library** | Locally saved stories | Bottom navigation | Left rail |
| **You** | Interest profile and feed teaching | Bottom navigation | Left rail |
| **Activity & review** | Advanced/system summary | Not in primary bottom nav | System section in left rail |

### 4.2 Mobile shell

Below the desktop breakpoint, the shell provides:

- a compact Signal Desk brand button that returns to **For You**;
- a top-bar search/explore button;
- a profile button that opens **You**;
- a fixed five-item bottom navigation;
- a fixed audio player above the bottom navigation;
- safe-area padding for devices with a home indicator.

### 4.3 Desktop shell

At desktop widths, the shell provides:

- a sticky left rail;
- Signal Desk branding and the subtitle **Personal AI briefing**;
- the five primary destinations;
- a pending moderation count when available;
- an **Activity & review** system entry;
- the status label **AI curation active**;
- a centered content column with the same hierarchy as mobile.

Desktop is an expanded version of the mobile information hierarchy, not a separate map-first product.

### 4.4 Accessibility and interaction rules

The active design uses:

- explicit text labels for primary actions;
- keyboard-usable buttons and disclosures;
- approximately 44px minimum targets for compact controls;
- visible status and error regions;
- reduced-motion handling in the stylesheet;
- no horizontal overflow at phone width;
- `Escape` to close the story reader;
- safe-area-aware fixed navigation and audio positioning.

---

## 5. For You

### 5.1 Purpose

**For You** is the default landing view. It answers:

> What changed, what deserves my attention, and what can wait?

The page starts with a calm date header and a short explanation:

> Your signal, with less noise.  
> Start with what changed. Go deeper only when it earns your attention.

### 5.2 Feed modes

The current feed switch has two choices:

- **For You** — the stories sorted by personalized signal score;
- **Frontier** — the same loaded stories sorted by importance, intended to expose important stories outside the user's usual interests.

The **Frontier** mode is a lightweight discovery mode. It is not yet a full Atlas graph.

### 5.3 Daily briefing card

The top card is labeled **Daily briefing** and shows the current date. It explains how many stories are selected for the chosen scan length and includes:

- **Play briefing**;
- **5 min**;
- **15 min**;
- **30 min**;
- **Full scan**;
- the status note **Written first · audio when ready**.

The time selector changes the number of stories represented by the briefing card. It does not remove the written feed.

### 5.4 Story sections

The feed groups stories into human-readable sections:

- **Must know** — featured story plus high-signal or high-importance items;
- **Worth knowing** — the useful middle of the feed;
- **Watch** — early, changing, or lower-signal developments;
- a quiet callout to **Explore frontier** for broader discovery.

The frontend translates raw ranking values into labels such as:

- **High signal** — worth your attention now;
- **Rising** — gaining attention;
- **Worth knowing** — relevant context;
- **Aging** — freshness is fading.

Raw scores are not the primary user-facing language.

### 5.5 Story card

Each card may show:

- signal label;
- category;
- relative age;
- title;
- short AI summary;
- matched-interest badge;
- source count;
- estimated reading time;
- **Read**;
- **Why this?**;
- save/remove-from-library control;
- feedback menu control.

Story cards use the API's real story content and source relationships. The frontend has an empty thumbnail treatment if no image is available.

### 5.6 Loading, empty, and error states

The feed provides:

- skeleton cards while stories load;
- **No stories yet** with **Retry feed** when the feed is empty;
- a visible **We couldn’t load the latest feed.** alert with a **Retry** button on API failure.

The written feed remains the fallback when audio is unavailable.

---

## 6. Explore

### 6.1 Purpose

**Explore** is the question-driven discovery view. It starts with search instead of a large graph.

The page presents:

- **Explore the frontier.**;
- the prompt **Search stories, topics, and sources. Start with a question, not a map.**;
- a search field labeled **Search stories, topics, sources**;
- a keyboard hint `⌘ K`;
- horizontal category filters.

### 6.2 Categories

The current category filters are:

- **All**;
- **Models**;
- **Tools**;
- **Research**;
- **News**;
- **Social**.

The current UI filters the stories already loaded in the client and displays up to 18 matching results.

### 6.3 Search behavior

Search checks the loaded story title, summary, source, and keywords. It is case-insensitive and updates the result list immediately.

The section label is:

- **Recently connected** when no filter is active;
- **Search results** when a query or category filter is active.

When nothing matches, the UI says:

> No stories match these filters. Try a wider search or clear the category.

### 6.4 Atlas status

Explore currently includes an **Atlas view** teaser. The intended future Atlas is:

- bounded rather than a giant canvas;
- phone-friendly topic clusters;
- connected story cards;
- a lightweight 2D relation view;
- an accessible list fallback.

The graph is not required for the current reader experience and is not rendered as the default home surface.

---

## 7. Briefing

### 7.1 Purpose

**Briefing** is the listening-oriented view for the daily summary, while keeping a written transcript and story chapters available.

The page states:

> A chaptered audio version of your signal feed, with a transcript and the source trail kept attached.

### 7.2 Daily briefing states

The primary action may show:

- **Play briefing**;
- **Pause briefing**;
- **Preparing briefing…**;
- **Generate today’s briefing**.

The written briefing remains available if no audio exists or audio generation fails.

### 7.3 Transcript and chapters

When a daily summary is available, the page can show:

- title;
- duration;
- **Show transcript** disclosure;
- story chapters derived from `story_ids`;
- chapter buttons that open the related story reader.

### 7.4 Persistent audio behavior

The audio player is mounted above the route content in `src/main.jsx`. There is one persistent HTML `<audio>` element.

Normal navigation does not:

- stop playback;
- replace the audio DOM node;
- reset the source;
- create a second audio element.

The player supports:

- play/pause;
- progress display;
- seeking;
- current time and duration;
- autoplay-blocked **Tap to play** recovery;
- media error status;
- close/clear;
- archive selection;
- generation loading and error state.

A full browser reload naturally recreates the application and resets transient playback state.

### 7.5 Audio archive

The player archive is opened through **Audio archive** when playable items exist. It lists generated audio newest first and identifies each row as:

- **Briefing**;
- **Story**.

Each row shows title, creation date, duration, and current-selection state.

The menu provides:

- **Generate new audio — Daily briefing**;
- **Generate new audio — This story again** when story audio is active;
- existing archive rows;
- an empty-state message when no audio exists.

Selecting a row loads it into the same player. Archive versions are distinguished by persisted `VoiceSummary` ID, so regenerating a story does not overwrite the identity of an older playable version.

### 7.6 Current generation status

The browser button, API handler, archive retention, and Jetson transport are implemented and verified in development. A real generation produced:

```text
POST /api/voice/ → HTTP 200
VoiceSummary     → #9
WAV              → /media/voice/daily-9.wav
Duration         → 134.96 seconds
```

The development backend uses `ella-v1-06b` on the Jetson through the dedicated NAS → Jetson SSH key. Generation remains subject to the configured TTS model/runtime behavior, and the automatic morning scheduler is not yet installed.

---

## 8. Library

### 8.1 Purpose

**Library** is the user's read-later space.

Stories are saved from:

- story cards;
- the story reader;
- the reader's **Save for later** action.

### 8.2 Current persistence model

Saved story IDs are stored in browser local storage under:

```text
signal-desk.saved
```

This means:

- saved stories persist across normal reloads in the same browser profile;
- saved state is local to that browser;
- saved state is not yet a server-synchronized account feature;
- clearing browser storage removes the saved list.

### 8.3 Empty state

When no stories are saved, the page shows:

> Your library is empty  
> Save a story when it deserves more time than you have right now.

---

## 9. You

### 9.1 Purpose

**You** is the personalization surface. It lets the user explicitly teach the feed rather than relying only on passive clicks.

The page states:

> Tell the system what deserves more attention. Every change is visible and reversible.

### 9.2 Interest profile

The profile displays up to 24 interest chips. Each chip shows:

- normalized keyword;
- **More** when weight is above neutral;
- **Less** when weight is below neutral;
- **Neutral** otherwise.

The current interest model starts at weight `1.0`, is capped at `3.0`, and has a floor of `0.1`.

### 9.3 Teach the feed

The form is labeled:

> Add a topic, story, or source

The user may enter:

- plain text such as `local inference`;
- a URL.

The frontend sends text or URL to the interests API. The backend asks the brain to extract topic keywords, with a local fallback if the brain call fails.

The success message can show:

- **Added: …**;
- **The feed is listening.**

### 9.4 Current limitations

The active UI previews future controls for pausing personalization, increasing serendipity, and reviewing recent feedback. Those controls are not yet implemented as a complete settings workflow.

---

## 10. Story reader

### 10.1 Opening and closing

Selecting a story opens a focused reader layer:

- full-screen-like on mobile;
- a centered reader surface with context rail on desktop;
- `Escape` closes the reader;
- the **← For You** action returns to the feed context.

The reader remembers its originating destination. Its back action is labeled **For You**, **Explore**, **Briefing**, or **Library** as appropriate, and closing returns to that view. If a related story is opened from inside the reader, the original destination remains the return point.

### 10.2 Reader header

The reader header includes:

- category;
- relative age;
- estimated reading time;
- title;
- signal label;
- source count;
- matched-interest state;
- save control;
- feedback control.

### 10.3 Reader actions

The main actions are:

- **Generate audio** when no story summary exists;
- **Play summary** when a story summary exists;
- **Pause summary** while it is playing;
- **Preparing audio…** during generation;
- **Save for later** or **Saved**;
- **Why am I seeing this?**;
- **Teach the feed**.

When story audio exists, the reader shows a persistent-audio note explaining that the audio remains available from any page.

### 10.4 Reader content sections

The reader presents:

1. **AI brief** — concise generated synthesis, explicitly tagged **Generated synthesis**;
2. **Why it matters** — implications from the research report or a safe fallback explanation;
3. **Key points** — up to four research facts, tagged **Source-aware**;
4. optional original video disclosure;
5. **Evidence** — expandable source ledger;
6. **Related developments** — linked story cards when available;
7. feedback and ranking actions.

### 10.5 Video stories

For a story with `is_video` and `video_id`, the reader provides:

> Watch the original video

The video is embedded lazily from YouTube. The written summary and source trail remain available if the embed cannot load.

---

## 11. Evidence ledger

### 11.1 Purpose

The evidence ledger makes provenance readable before any graph view.

It is opened through the **Evidence** disclosure in the reader and is labeled:

> Evidence ledger

The introductory text explains that sources are grouped by how they support or qualify the story.

### 11.2 Source groups

The current frontend groups sources into:

| Group | Examples of source kinds |
|---|---|
| **Primary** | official, company, press release, government, filing |
| **Corroborating** | analysis, research, academic, news, journalism, benchmark |
| **Context** | Reddit, social, X/Twitter, YouTube, discussion, community |

Unknown source kinds currently fall back to the corroborating group.

Each source row may include:

- source name;
- source kind;
- short support/qualification description;
- **Open original** external link.

The current API does not provide source excerpts or a formal claim-level evidence schema. The ledger therefore avoids inventing quotations. A no-source state is shown when source details are unavailable.

### 11.3 Current graph boundary

The full relation graph is deferred. The intended information model distinguishes:

- sourced fact;
- cross-source synthesis;
- AI interpretation or prediction.

That distinction should be made explicit in a future claims/evidence schema rather than inferred from a decorative graph.

---

## 12. Why this story?

### 12.1 Purpose

**Why this story?** explains the ranking context without exposing raw prompts or chain-of-thought.

The sheet is a modal bottom sheet on mobile and a modal-style disclosure on desktop.

### 12.2 Current reasons

The frontend derives up to four reasons from current API fields:

- **High importance this morning** when importance or signal is high;
- **Rising in today’s signal feed** for a moderately elevated signal;
- **Matches your interest in …** when a learned interest matches;
- **Covered by N sources** when multiple sources are attached;
- **Fresh in the last day** for recent items;
- **Relevant to the current AI landscape** as a safe fallback.

The sheet also notes:

> Your feedback changes future ranking. You can always adjust or undo it from You.

The explanation is intentionally limited to observable ranking inputs. It does not present unsupported causal claims.

---

## 13. Feedback and learning

### 13.1 Feedback menu

The menu is labeled **Teach the feed** and asks:

> What should change?

Available actions:

- **More like this**;
- **Less like this**;
- **Not relevant to me**;
- **Too speculative**;
- **Poor source**;
- **Important but under-ranked**.

The current backend contract stores a single story vote of `1`, `-1`, or `0`. Several reason labels map to that existing contract until a richer reason schema is added.

### 13.2 Immediate behavior

The frontend:

1. closes the feedback sheet immediately;
2. displays a visible status message;
3. optimistically adjusts the story's local signal position;
4. sends the vote to the backend;
5. reloads the feed if the request fails.

The status message explains that the feed will adjust and that undo is available from **You**. The current visible control is **Dismiss**; complete server-side undo history is future work.

### 13.3 Backend learning model

`Feedback` is one-to-one with `Story`:

- `+1` is a like;
- `-1` is a dislike;
- `0` deletes the vote.

Keyword weights are adjusted when a non-zero vote is submitted:

- like delta: `+0.15`;
- dislike delta: `-0.25`;
- minimum interest weight: `0.1`;
- maximum interest weight: `3.0`.

Existing keyword rows are adjusted; if a keyword is not yet in the interest table, the backend creates it near neutral plus the vote delta.

### 13.4 Ranking formula

The backend calculates base signal as:

```text
signal = importance × exp(−age / half_life)
```

Current decay half-lives in `ingest/pipeline.py` are:

| Decay | Half-life |
|---|---:|
| `slow` | 96 hours |
| `medium` | 48 hours |
| `fast` | 24 hours |
| `very_fast` | 12 hours |

Personal signal then applies:

```text
personal_signal = base signal × interest factor × vote factor
```

Vote factors:

- like: `×1.5`;
- dislike: `×0.5`;
- no vote: `×1.0`.

Interest factors are neutral when there is no matching profile and are clamped between the configured boost and penalty bounds.

**Known documentation issue:** the settings payload contains explanatory prose referring to a different long half-life for some categories. The executable scoring code currently uses the four values above. The explanatory text should be reconciled before it is treated as a user-facing contract.

---

## 14. Content and ingestion pipeline

### 14.1 Sources

The backend supports:

- arXiv;
- Hacker News;
- curated RSS feeds;
- Reddit;
- YouTube channel RSS;
- bounded metadata-only YouTube discovery.

YouTube discovery uses interest-driven and seed queries. Current defaults are six queries with up to five results per query, with bounded settings of 1–12 queries and 1–10 results per query.

Search results are not downloaded as full media during discovery. They enter the same signal and moderation flow as other sources.

### 14.2 Pipeline stages

The main pipeline is:

```text
fetch
  → persist new signals
  → cheap local dedupe
  → durable Hermes moderation dispatch
  → claimed approve/reject decision
  → durable Story publication
  → brain classification and summary
  → lower-priority deep research
  → thumbnail attachment
  → personalized ranking
```

### 14.3 Fetch and persistence

Each fetcher is isolated so one source failure should not stop the full ingest cycle. New signals are deduplicated by URL and content hash.

### 14.4 Dedupe

A cheap title-overlap comparison runs before an expensive brain call. Recent stories are compared using normalized title tokens. Strong local matches are attached to the existing story as duplicate signals.

The brain also receives existing-story context for classification and duplicate decisions.

### 14.5 Moderation

New signals can be held as `pending` in Hermes moderation mode. The documented operating model is:

1. ingest creates signals;
2. pending queue exposes them;
3. Hermes reviews and approves or rejects;
4. only approved signals consume later classification and publishing work.

The management commands are:

```bash
python manage.py pending_signals [--limit N] [--as-json]
python manage.py moderate <signal_id> approve|reject [--moderator NAME]
```

The moderation queue is exposed to the dashboard through `/api/queue/`.

### 14.6 Classification and story creation

Classification assigns:

- category;
- importance from 0.0 to 1.0;
- decay profile;
- title normalization;
- duplicate status and target;
- topic keywords.

Valid categories are `models`, `tools`, `research`, `news`, and `social`.

A `Story` is a deduplicated event with multiple associated `Signal` rows.

### 14.7 Deep research

Approved stories can receive a research pass that:

1. extracts article full text with Trafilatura or fetches a YouTube transcript;
2. finds a source image where possible;
3. asks the brain for key facts, analysis, implications, and confidence;
4. stores the result as a JSON research report.

Research output is exposed to the frontend as `research` and rendered in the reader.

### 14.8 Thumbnails

The system prefers real source images:

- `og:image` or `twitter:image`;
- in-article images;
- YouTube thumbnails.

The selected image is resized/cropped and stored under media. If no source image exists, the pending thumbnail workflow can provide a topic-specific AI image fallback.

Useful commands:

```bash
python manage.py pending_thumbs [--limit N] [--as-json]
python manage.py link_thumbs
```

### 14.9 Manual ingest

The backend command is:

```bash
python manage.py ingest
```

The HTTP refresh endpoint creates an `IngestRun` and starts ingestion in a background thread. In Hermes mode the run creates a durable moderation dispatch; the content worker sends a signed HMAC V2 event to the Pi Hermes gateway. The briefing worker waits for run-scoped moderation and Story publication without holding its worker lease.

---

## 15. Backend data model

### 15.1 Signal

A raw source item before or during deduplication.

Important fields:

- source kind;
- URL;
- title and text;
- author and published time;
- content hash;
- classification fields;
- moderation status;
- duplicate target;
- optional YouTube video ID.

### 15.2 Story

A deduplicated event made from one or more signals.

Important fields:

- title and summary;
- category;
- importance and decay;
- canonical URL;
- thumbnail and hero thumbnail;
- video ID;
- research report;
- keyword list;
- published time;
- many-to-many signal relationships.

### 15.3 IngestRun

Records one ingestion cycle:

- running, done, or failed;
- fetched count;
- new signal count;
- stories created/updated;
- error text;
- start and finish times.

### 15.4 Setting

Key/value settings include:

- moderation mode;
- YouTube enabled;
- YouTube discovery enabled;
- query and result limits;
- source blacklist.

### 15.5 Interest

A normalized topic keyword and its learned weight.

### 15.6 Feedback

One current vote per story, with value `1` or `-1`.

### 15.7 VoiceSummary

A generated daily or story audio summary:

- kind: `daily` or `story`;
- optional story relation;
- title and script;
- WAV file;
- duration;
- model name;
- daily story IDs;
- timestamps.

Successful generations are retained so the archive can contain multiple versions.

### 15.8 BrainLog

Records brain processing stages:

- classify;
- summarize;
- research;
- moderate.

It stores stage status, duration, prompts, response, and errors. Raw logs are an advanced/system diagnostic surface and should not be exposed casually to untrusted users.

---

## 16. API contract

All frontend requests use the relative `/api` prefix. In local development Vite proxies to Django; in NAS development it proxies to the backend Compose service.

### 16.1 Stories

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/stories/` | Feed, filtering, and ranking |
| `GET` | `/api/stories/<id>/` | One story payload |
| `GET` | `/api/stories/<id>/logs/` | Brain logs for a story |
| `POST` | `/api/stories/<id>/feedback/` | Store `1`, `-1`, or `0` vote |
| `POST` | `/api/stories/<id>/find_more/` | Search for similar signals and queue them for moderation |

Story list query parameters:

```text
category=<category slug>
q=<search term>
trend=<comma-separated story IDs>
```

The story serializer exposes:

```text
id, title, summary, category, importance, signal,
keywords, matched, feedback, fit, timeAgo,
source, sources, related, decay, url,
thumbnail, hero_thumbnail, published_at,
is_video, video_id, research
```

### 16.2 Settings

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/settings/` | Read current settings and formula metadata |
| `POST` | `/api/settings/` | Update validated setting fields |

The backend validates moderation mode and bounded YouTube query settings.

### 16.3 Personalization

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/interests/` | Read interest keywords and weights |
| `POST` | `/api/interests/` | Learn from text/URL or delete keywords |

Example conceptual payloads:

```json
{"text": "local inference"}
```

```json
{"url": "https://example.invalid/article"}
```

```json
{"delete": ["old-topic"]}
```

### 16.4 Queue and activity

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/queue/` | Pending count, preview, last brain activity |
| `GET` | `/api/stream/?limit=50` | Brain/moderation activity events |
| `POST` | `/api/ingest/run/` | Trigger background ingest and moderation |

The activity stream supports `since=<ISO timestamp>` polling and a bounded `limit`.

### 16.5 Voice

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/voice/` | Latest daily/story summaries plus playable archive |
| `POST` | `/api/voice/` | Generate a new daily briefing |
| `POST` | `/api/voice/story/<id>/` | Generate a story brief |

A voice summary payload contains:

```text
id, kind, title, script, audio_url,
duration_seconds, model, story_id,
story_title, story_ids, created_at
```

Generation returns `503` when the brain/TTS stage cannot complete. The frontend displays that state and leaves the written briefing available.

### 16.6 Development media

When Django debug mode is enabled, `/media/` serves development media, including:

```text
/media/thumbs/...
/media/voice/...
```

Media serving is a development convenience, not a production security design.

---

## 17. Frontend architecture

### 17.1 Entry point

`src/main.jsx` mounts the audio provider above `App`:

```jsx
<AudioPlayerProvider>
  <App />
</AudioPlayerProvider>
```

StrictMode is intentionally omitted because the project contains a known React 19 / R3F double-mount issue in the legacy 3D system.

### 17.2 Application composition

`src/App.jsx` owns:

- active view;
- feed mode;
- time budget;
- selected story;
- Why This state;
- feedback state;
- local saved IDs;
- immediate status notices;
- archive synchronization;
- generation-handler registration.

### 17.3 Store

`src/store.js` uses Zustand for:

- stories and loading/error state;
- settings;
- queue and activity state;
- interests;
- votes and find-more actions;
- voice summaries and generation state;
- manual ingest trigger.

### 17.4 View models

Pure helpers are kept outside components:

- `src/viewModels/story.js` — labels, date, reading time, evidence groups, Why This, feedback options;
- `src/viewModels/audio.js` — time formatting, track normalization, archive sorting, and summary-to-track conversion.

This keeps presentation logic separate from backend ranking logic.

### 17.5 Legacy surface

Legacy 3D/HUD components remain in the repository for now, including the old Three.js/mindmap surface and earlier voice component. They are not the active Signal Desk shell. They should not be reintroduced as competing navigation, audio, or provider implementations without a deliberate migration decision.

---

## 18. Styling and responsive behavior

### 18.1 Visual system

The current visual system uses:

- dark neutral background;
- restrained purple/blue accent;
- readable high-contrast typography;
- subtle borders and surfaces;
- calm cards rather than neon HUD panels;
- rounded corners and restrained shadows.

Key design tokens live in `src/design/tokens.css`.

### 18.2 Breakpoints

The active stylesheet uses:

- mobile-first base layout;
- enhanced layout from `min-width: 640px`;
- desktop rail from `min-width: 1024px`;
- reduced-motion rules through `prefers-reduced-motion`.

### 18.3 Fixed surfaces

The bottom navigation and persistent player are fixed surfaces. Content reserves bottom space so they do not cover the final story actions.

The player is above the bottom nav on mobile and is aligned with the content area on desktop.

---

## 19. Operations and maintenance

### 19.1 Local frontend checks

From the project root:

```bash
npm test
npm run lint
npm run build
git diff --check
```

Current verified result:

```text
10 frontend tests passed
lint passed
production build passed
git diff --check passed
```

### 19.2 Local backend checks

Run from `backend/` and always remove the ambient `PYTHONPATH` so the project virtual environment is used:

```bash
env -u PYTHONPATH .venv/bin/python manage.py check
env -u PYTHONPATH .venv/bin/python manage.py test
```

Current verified result:

```text
System check: no issues
38 Django tests passed
```

### 19.3 NAS development inspection

```bash
ssh nas 'cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev && docker compose ps'
ssh nas 'cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev && docker compose logs --tail=100 backend frontend'
```

Read-only HTTP checks:

```bash
curl -i http://192.168.1.2:8003/
curl -i http://192.168.1.2:8003/api/stories/
curl -i http://192.168.1.2:8003/api/voice/
```

### 19.4 Development lifecycle

```bash
cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev
docker compose config --quiet
docker compose ps
docker compose logs --tail=100 backend frontend
```

Use `docker compose up -d --build` or `docker compose down` only when an explicitly approved development lifecycle change is required. Do not use the development project commands against the production Compose directory.

### 19.5 Data integrity

Before any deliberate data work:

- verify the active Compose project path;
- verify the database path is the development path;
- verify media is the development media path;
- run SQLite integrity checks;
- do not copy development data over production.

---

## 20. Security and safety rules

- The dashboard is LAN-oriented and currently has no application login.
- Do not expose `:8002` or `:8003` outside the trusted network without authentication and a reverse proxy.
- Provider API keys and Codex OAuth credentials stay on the Pi.
- Use only dedicated bridge authentication material on the NAS; document it as `[REDACTED]`.
- Do not publish the raw Pi bridge port.
- Do not reuse port `8123`.
- Do not copy the complete `~/.hermes` directory into the dashboard container.
- Treat `/api/stories/<id>/logs/` as an advanced diagnostic endpoint because it returns raw prompts and responses.
- Do not treat a successful button click as proof of an external side effect. For generation, verify the POST response, persisted `VoiceSummary`, WAV URL, and player selection.
- Do not run generation acceptance against production.
- Do not claim an audio feature is ready for promotion while the TTS route returns `503` in development.

---

## 21. Current implementation status

### Implemented and verified

- mobile-first Signal Desk shell;
- desktop rail and mobile bottom navigation;
- For You feed;
- Frontier feed mode;
- daily briefing card and time budgets;
- story cards and reader layer;
- evidence ledger and source links;
- Why This sheet;
- feedback menu and immediate confirmation;
- local saved-story Library;
- interest teaching in You;
- search and category Explore view;
- persistent root-level audio player;
- daily/story shared audio tracks;
- audio progress, seek, pause, close, and autoplay recovery;
- audio archive payload and UI;
- retention of successful generated voice summaries;
- frontend and backend automated tests;
- isolated NAS development deployment;
- development API and media routes;
- no production promotion.

### Implemented and verified in development

- real new daily audio generation from the NAS development UI;
- real new story audio generation transport is available through the same verified Jetson path, pending a separate story-generation click;
- medium-reasoning voice-script composition;
- tolerant JSON normalization in the Pi bridge;
- dedicated read-only NAS → Jetson SSH/SCP transport;
- successful daily briefing generation and archive persistence.
### Deferred or incomplete

- server-synchronized user accounts;
- persistent Library across browsers/devices;
- full Atlas graph and relation labels;
- formal claim-level evidence schema with excerpts and confidence;
- complete System workspace controls;
- complete moderation UI redesign;
- full feedback reason persistence and historical undo;
- authentication and authorization;
- production promotion of the Signal Desk frontend;
- a final decision and implementation for the NAS-to-TTS transport boundary.

---

## 22. Acceptance checklist

### Product

- [x] Initial view is For You rather than a map.
- [x] Mobile navigation uses five clearly labeled destinations.
- [x] Desktop uses the same hierarchy with a rail.
- [x] Story cards open a focused reader.
- [x] Reader exposes AI brief, implications, key points, evidence, and related stories where available.
- [x] Sources are grouped and can be opened externally.
- [x] Why This explains observable ranking inputs.
- [x] Feedback actions are labeled and immediately acknowledged.
- [x] Library and You views have understandable empty/success states.
- [x] Written content remains available when audio is unavailable.

### Technical

- [x] Existing Django API contracts remain in use.
- [x] Development and production paths are separate.
- [x] Provider credentials remain on the Pi.
- [x] Audio state is root-mounted.
- [x] One persistent HTML audio element is used.
- [x] Archive versions are retained and distinguishable.
- [x] Frontend tests pass.
- [x] Backend tests pass.
- [x] Build and lint pass.
- [x] Development endpoints return successful responses for normal reads.

### Remaining release gate

- [x] Configure and verify an approved TTS transport in isolated development.
- [x] Perform a real daily generation and verify a new archive row and playable WAV.
- [ ] Perform a real story-audio generation and verify a new archive row and playable WAV.
- [ ] Add and verify the automatic morning scheduler.
- [ ] Repeat browser acceptance on the final development build.
- [ ] Review the full dashboard against the product contract.
- [ ] Only then consider a separately approved production promotion.

---

## 23. Source provenance

This handout was grounded in the following repository sources:

### Product and UX

- `docs/plans/2026-08-25-signal-desk-phase1.md`
- `src/App.jsx`
- `src/components/shell/AppShell.jsx`
- `src/components/shell/DesktopRail.jsx`
- `src/components/shell/BottomNav.jsx`
- `src/components/views/Views.jsx`
- `src/components/stories/StoryCard.jsx`
- `src/components/stories/BriefingCard.jsx`
- `src/components/stories/StoryReader.jsx`
- `src/components/evidence/EvidenceLedger.jsx`
- `src/components/evidence/WhyThisSheet.jsx`
- `src/components/feedback/FeedbackMenu.jsx`
- `src/viewModels/story.js`
- `src/data/nodes.js`

### Audio

- `src/main.jsx`
- `src/components/audio/AudioPlayer.jsx`
- `src/components/audio/AudioPlayerContext.js`
- `src/components/audio/useAudioPlayer.js`
- `src/viewModels/audio.js`
- `backend/brain/voice.py`
- `backend/brain/tts.py`
- `backend/brain/test_voice_api.py`

### Frontend state and API

- `src/store.js`
- `src/api.js`
- `vite.config.js`
- `package.json`

### Backend/API

- `backend/config/urls.py`
- `backend/config/settings.py`
- `backend/brain/views.py`
- `backend/brain/serializers.py`
- `backend/brain/models.py`
- `backend/brain/taste.py`
- `backend/ingest/pipeline.py`
- `backend/ingest/fetchers.py`
- `backend/ingest/research.py`
- `backend/README.md`
- `backend/brain/management/commands/`

### Deployment and operations

- `docker-compose.dev.yml`
- `Dockerfile.backend`
- `NAS_DEVELOPMENT.md`
- `README.md`
- `src/design/tokens.css`
- `src/App.css`

### Verification recorded

- `npm test` — 10 passed;
- `npm run lint` — passed;
- `npm run build` — passed;
- `git diff --check` — passed;
- `env -u PYTHONPATH .venv/bin/python manage.py check` — passed;
- `env -u PYTHONPATH .venv/bin/python manage.py test` — 38 passed;
- development root/API/media/browser checks — passed for normal reads and existing audio;
- real development daily audio-generation click — HTTP 200, `VoiceSummary #9`, valid 134.96-second WAV, archive read-back successful;

---

## 24. Related documents

- `docs/plans/2026-08-25-signal-desk-phase1.md` — Phase 1 product contract and screen map;
- `docs/development/SIGNAL_DESK_AUDIO_DEVELOPMENT_HANDOUT.md` — audio-only technical handout;
- `docs/development/2026-08-25-signal-desk-audio-development-log.md` — audio implementation and blocker log;
- `NAS_DEVELOPMENT.md` — isolated NAS development workflow.

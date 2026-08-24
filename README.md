# AI News Dashboard

A self-hosted AI-curated news dashboard. A Django backend ingests and moderates AI-related news signals, and a React frontend presents them as an interactive 3D knowledge space.

## Stack

- **Backend:** Django + Django REST Framework + SQLite, with ingestion, moderation, keyword/taste scoring, research reports, and TTS voice summaries
- **Frontend:** React (Vite) with a Three.js scene, queue/stream panels, interests, and search
- **Integrations:** YouTube discovery, AI thumbnail generation, Ollama-powered brain bridge

## Quick start

Backend (Python 3.12+):

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
NEWS_DASHBOARD_SECRET_KEY=anything .venv/bin/python manage.py migrate
NEWS_DASHBOARD_SECRET_KEY=anything .venv/bin/python manage.py runserver 127.0.0.1:8004
```

Frontend (Node 20+):

```bash
npm install
npm run dev
```

Open `http://127.0.0.1:5173` — Vite proxies `/api` and `/media` to the local Django server.

## Configuration

- `NEWS_DASHBOARD_SECRET_KEY` — Django secret key (env; a local-dev fallback is used when unset)
- `BRAIN_API_KEY` / `OLLAMA_API_KEY` — optional brain-bridge credential; otherwise resolved from `~/.hermes/pi-hermes-bridge.env` or `~/.hermes/ollama_api_key.txt`
- SQLite databases are local-only and gitignored

## Layout

- `backend/brain/` — core app: signals, stories, moderation, taste scoring, voice summaries
- `backend/ingest/` — feed ingestion, research, thumbnail pipeline
- `src/` — React frontend (3D scene, panels, stream queue)
- `ops/`, `tts-handoff/`, `jetson-tts-*/` — private infra and voice artifacts, not published

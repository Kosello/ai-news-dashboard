# Signal Desk Audio Development Log

**Date:** 2026-08-25  
**Scope:** Persistent audio player, archive dropdown, and on-demand generation  
**Environment:** NAS development only (`192.168.1.2:8003`)  
**Production:** Not modified

---

## Timeline

### 1. Existing implementation inspected

Reviewed:

- `src/components/audio/AudioPlayer.jsx`
- `src/components/audio/useAudioPlayer.js`
- `src/viewModels/audio.js`
- `src/App.jsx`
- `src/store.js`
- `src/api.js`
- `src/components/stories/StoryReader.jsx`
- `src/components/views/Views.jsx`
- `backend/brain/views.py`
- `backend/brain/voice.py`
- `backend/brain/tts.py`
- `backend/brain/models.py`
- development Compose configuration

Finding: persistent playback already existed, but the API exposed only the latest daily/story summaries and older generated rows were deleted.

### 2. Tests written first

Added:

- archive track normalization tests in `tests/audio-view-model.test.mjs`;
- voice archive API and retention tests in `backend/brain/test_voice_api.py`.

The new tests initially failed as expected because archive helpers and archive API behavior did not yet exist.

### 3. Backend archive behavior implemented

Changed `backend/brain/views.py`:

- `GET /api/voice/` now returns `archive`;
- archive is newest-first and contains playable summaries;
- latest daily summary remains in `daily`;
- latest summary per story is selected correctly in `stories`;
- payload now includes `story_id` and `story_title`.

Changed `backend/brain/voice.py`:

- successful daily generations are retained;
- successful story generations are retained;
- incomplete failed rows are still deleted.

No migration was needed.

### 4. Frontend archive model implemented

Changed `src/viewModels/audio.js`:

- added generic `audioSummaryTrack()`;
- added `archiveAudioTracks()`;
- added version-specific story track IDs;
- added archive date formatting;
- kept daily/story helpers compatible with existing callers.

### 5. Persistent player archive UI implemented

Changed `src/components/audio/AudioPlayer.jsx`:

- archive state and normalization;
- archive dropdown menu;
- archive row selection;
- daily generation action;
- current-story regeneration action;
- generation busy/error states;
- compact archive launcher when no track is selected;
- automatic player selection after successful generation.

Changed `src/App.jsx`:

- registered the existing Zustand voice generator with the root player;
- synchronized API archive rows into the player;
- refreshed voice data after a successful generation.

Changed `src/components/stories/StoryReader.jsx`:

- story track IDs now include the generated summary ID so archived versions remain distinct.

Changed `src/App.css`:

- fixed player archive menu;
- empty-player launcher;
- archive rows and generation controls;
- mobile-safe player sizing;
- 44px interactive controls where applicable.

### 6. Automated verification

Frontend:

```text
npm test       PASS — 10 tests
npm run lint   PASS
npm run build  PASS
 git diff --check PASS
```

Backend:

```text
manage.py check PASS
manage.py test  PASS — 38 tests
```

### 7. NAS development synchronization

The updated source was synchronized to:

```text
/mnt/user/appdata/ai-news-dashboard-dev/source
```

Production was not synchronized or promoted.

The live development API then returned:

- `daily`: latest daily summary;
- `stories`: latest story summaries;
- `archive`: two existing playable entries.

### 8. Browser archive verification

On `http://192.168.1.2:8003/`:

- archive launcher appeared;
- dropdown opened;
- daily and story rows appeared;
- generation control appeared;
- selecting an archive item loaded the WAV into the persistent player;
- the menu closed after selection;
- one `<audio>` element remained mounted.

A stale HMR context was observed once after source synchronization. A cache-busting page reload produced a clean page with no runtime exceptions. This was a development-tab refresh issue, not a persistent application error.

### 9. Real generation attempt

A real browser click was performed on:

```text
Generate new audio → Daily briefing
```

Development API result:

```text
POST /api/voice/ -> 503
archive before  -> 2 rows
archive after   -> 2 rows
new WAV         -> none
new VoiceSummary-> none
```

The UI handler did run and surfaced the API failure. It is not correct to report the button as fully working in the current NAS environment.

### 10. Root cause investigation

Inside the live NAS development backend container:

```text
ssh executable: absent
scp executable: absent
SSH config:     absent
TTS helper:     absent
JETSON_HOST:    jetson
JETSON_HARNESS: /home/kosello/tts-test/scripts/run_tts.sh
tts_available(): true
```

`brain/tts.py` is configured to invoke the Jetson route using SSH/SCP for the daily `ella-v1-06b` model. The container cannot execute that route. The optimistic `tts_available()` check does not validate the actual transport prerequisites.

No infrastructure or credential changes were made after this finding.

### 11. User stop instruction

The user instructed the assistant to stop implementation and create the development log and documentation. Work therefore stopped at the documented blocker. No SSH client installation, Compose mount, secret transfer, service restart, or production change was performed.

---

## 12. Fix implemented and verified

The approved fix was applied to the development path only:

- voice script composition now requests **medium reasoning**;
- the Pi bridge honors the requested reasoning level instead of forcing `max`;
- the bridge normalizes strict, fenced, or embedded JSON objects before returning them;
- the NAS backend image now includes `openssh-client`;
- the dedicated NAS → Jetson key is mounted read-only into the development backend;
- a dedicated SSH config and pinned Jetson host key are mounted read-only;
- the in-container `ssh` and `scp` transport was verified against the Jetson;
- a short `ella-v1-06b` TTS smoke test returned a valid 2.88-second WAV.

The full dashboard path then succeeded:

```text
POST /api/voice/       -> HTTP 200
VoiceSummary           -> #9
Title                  -> Daily briefing · 2026-08-25
Model                  -> ella-v1-06b
Duration               -> 134.96 seconds
WAV                    -> /media/voice/daily-9.wav
Archive IDs            -> [9, 7, 2]
Media response         -> HTTP 200, RIFF WAV
```

Verification also passed:

```text
Django system check    -> passed
Django tests            -> 38 passed
Bridge regression tests -> passed
Development root       -> HTTP 200
Production root        -> HTTP 200; untouched
```

The 06:30 daily scheduler remains a separate follow-up. Manual daily generation is now working in development; scheduling should be added only after deciding whether the job belongs on the Pi or NAS.

---

## Final result

The archive feature and persistent player work for existing audio. The generation path is now working in the isolated NAS development environment: the brain bridge accepts medium-reasoning voice requests, the backend can reach the Jetson through the dedicated SSH transport, and the dashboard successfully generated and persisted daily briefing `VoiceSummary #9` with a valid 134.96-second WAV.

The full handout is here:

```text
docs/development/SIGNAL_DESK_AUDIO_DEVELOPMENT_HANDOUT.md
```

The next action requires a separate decision about the TTS boundary and any required SSH/service credentials.

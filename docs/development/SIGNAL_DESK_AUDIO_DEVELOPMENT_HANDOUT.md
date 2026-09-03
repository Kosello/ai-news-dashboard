# Signal Desk Audio Development Handout

**Date:** 2026-08-25  
**Project:** AI News Dashboard / Signal Desk  
**Environment:** Isolated NAS development only  
**Development URL:** `http://192.168.1.2:8003/`  
**Production URL:** `http://192.168.1.2:8002/`  
**Status:** Archive UI implemented and verified; real on-demand TTS generation is currently blocked by the NAS container's TTS transport.

---

## 1. Executive summary

Signal Desk now has a root-level persistent audio player. The player remains mounted while the user switches between For You, Explore, Briefing, Library, You, and the story reader.

The player also has an audio archive dropdown. It can:

- list previously generated daily and story audio;
- select an archived item and load it into the same persistent player;
- show title, kind, creation time, and duration;
- offer `Generate new audio` for a new daily briefing;
- offer `Generate new audio → This story again` when the current track is a story;
- add a successful newly generated summary to the archive and select it automatically;
- show generation errors without losing the existing player state.

The important limitation is that the UI path and archive selection work, but an actual generation request on the NAS development stack returned HTTP `503`. No new audio row was created by that test.

The failure is environmental, not a missing button handler:

- the NAS backend container has no `ssh` executable;
- the NAS backend container has no `scp` executable;
- the container has no SSH configuration or TTS credentials/route mounted;
- `brain/tts.py` is configured to use the Jetson route for the daily model;
- the API therefore cannot reach the configured TTS harness.

Production was not modified or promoted.

---

## 2. Scope and boundaries

### Included

- persistent root-level audio player;
- shared playback for daily and story summaries;
- audio archive API payload;
- retention of earlier generated `VoiceSummary` rows;
- archive dropdown and selection UI;
- generation controls and visible error state;
- frontend and backend tests;
- isolated NAS development synchronization;
- development documentation.

### Explicitly not included

- production deployment or promotion;
- production database or media changes;
- gateway restart or shutdown;
- provider credential movement;
- Codex OAuth movement;
- adding SSH credentials to the NAS container;
- installing a TTS transport into the NAS container;
- changing the Pi bridge security boundary;
- choosing a new TTS host or model.

Those decisions require a separate, explicit implementation step.

---

## 3. Runtime topology

```text
Phone / Mac browser
        |
        | HTTP over LAN or WireGuard-routed LAN subnet
        v
192.168.1.2:8003
        |
        +-- Vite development frontend :5173 inside the frontend container
        |
        +-- /api proxy -> backend:8000
                              |
                              +-- Django API
                              +-- Pi Hermes/Codex bridge for brain work
                              +-- configured Jetson/remote TTS route (currently unavailable in container)
```

Development is isolated under:

```text
NAS source:   /mnt/user/appdata/ai-news-dashboard-dev/source
NAS data:     /mnt/user/appdata/ai-news-dashboard-dev/data
NAS secrets:  /mnt/user/appdata/ai-news-dashboard-dev/secrets
Compose:      /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev
```

Production remains separate:

```text
Production Compose: /boot/config/plugins/compose.manager/projects/AI-News-Dashboard
Production URL:     http://192.168.1.2:8002/
```

The development database and media are independent snapshots. Do not copy development data back over production.

---

## 4. Frontend architecture

### Root provider

`src/main.jsx` mounts:

```jsx
<AudioPlayerProvider>
  <App />
</AudioPlayerProvider>
```

The provider owns the single HTML audio element and is above route/view rendering. It therefore survives normal Signal Desk navigation.

### Player state

`src/components/audio/AudioPlayer.jsx` owns:

- current track;
- archive rows;
- playing/paused state;
- current position;
- duration;
- autoplay-blocked state;
- media error state;
- archive menu open/closed state;
- generation-in-progress state;
- generation error state;
- one persistent `<audio>` element.

`src/components/audio/useAudioPlayer.js` exposes the context hook.

`src/components/audio/AudioPlayerContext.js` contains the shared React context object.

### Track identity

`src/viewModels/audio.js` normalizes API summaries into player tracks.

Daily tracks use IDs such as:

```text
daily-7
```

Story versions use IDs such as:

```text
story-387-2
```

The story summary ID is included so that two generated versions of the same story do not collapse into one player identity.

### Navigation continuity

Story reader and briefing components do not own audio elements. They call the shared player through callbacks. A route change therefore does not unmount the media element.

The player is positioned above the mobile bottom navigation. Page and reader bottom padding reserve space for it.

### Archive menu behavior

The menu is available in two player states:

1. When a track is active, the player shows a dropdown control beside the track metadata.
2. When no track is active, a compact `Audio archive` / `Generate audio` launcher remains above the bottom navigation.

The menu contains:

- `Generate new audio — Daily briefing`;
- `Generate new audio — This story again` when the current track is a story;
- archive entries ordered newest first;
- the current item highlighted;
- generation error status;
- empty archive guidance.

Selecting an archive row calls `playTrack` directly. It does not navigate away and does not create another audio element.

---

## 5. Backend/API architecture

### Existing endpoints

```text
GET  /api/voice/
POST /api/voice/
POST /api/voice/story/<story_id>/
```

### Updated GET payload

`GET /api/voice/` now returns:

```json
{
  "daily": { "...": "latest daily summary" },
  "stories": {
    "387": { "...": "latest summary for story 387" }
  },
  "archive": [
    { "...": "newest playable summary" },
    { "...": "older playable summary" }
  ]
}
```

Archive rows include the existing summary fields plus:

```json
{
  "story_id": 387,
  "story_title": "Story title"
}
```

Only summaries with an audio file are included in `archive`.

The `daily` field remains the latest daily summary. The `stories` object now correctly selects the latest summary per story when multiple generated versions exist.

### Retention change

Previously:

- generating a daily summary deleted older daily summaries;
- generating a story summary deleted older summaries for that story.

Now successful generations are retained in `VoiceSummary`, which makes an actual archive possible. Failed generations still delete their incomplete row.

No database migration is required because the existing `VoiceSummary` schema already supports multiple rows.

---

## 6. Generation flow

The intended successful flow is:

```text
Archive menu
  -> AudioPlayerProvider.requestGenerate()
  -> App's registered generation handler
  -> Zustand generateVoice()
  -> POST /api/voice/ or POST /api/voice/story/<id>/
  -> brain.voice composition
  -> brain.tts.generate_speech()
  -> VoiceSummary + WAV
  -> API summary payload
  -> provider prepends archive row
  -> provider selects and plays new track
```

The provider registers its generation callback through the audio context. This keeps the player UI at root scope while allowing `App` to use the existing Zustand voice-generation actions.

The store continues to update the latest daily/story entries after generation. The provider also refreshes the voice API after a successful generation so the archive state converges with the server.

---

## 7. Actual verification performed

### Frontend gates

```text
npm test       PASS — 10 tests
npm run lint   PASS
npm run build  PASS
 git diff --check PASS
```

### Backend gates

```text
Django system check PASS
Django test suite   PASS — 38 tests
```

### API and NAS checks

```text
GET /                    200
GET /api/stories/        200
GET /api/queue/          200
GET /api/interests/      200
GET /api/voice/          200
```

The live development voice archive returned two existing playable rows:

- one daily briefing;
- one story summary.

### Browser archive verification

On the actual development URL:

```text
http://192.168.1.2:8003/
```

Verified:

- empty player launcher is visible;
- archive dropdown opens;
- archive contains daily and story rows;
- generation button is visible;
- archive selection loads the selected WAV into the persistent player;
- menu closes after selection;
- exactly one `<audio>` element remains mounted;
- no runtime exception after a clean page reload;
- mobile document width remains equal to the viewport width.

### Browser generation verification

A real click on `Generate new audio → Daily briefing` was performed against `:8003`.

Observed result:

```text
POST /api/voice/ -> HTTP 503
archive count before: 2
archive count after:  2
new VoiceSummary:    none
```

The UI correctly surfaced the failure as an audio-generation error. The button handler therefore works, but the actual TTS backend route is not available in the current NAS container.

---

## 8. Current TTS blocker

### Configured route

`backend/brain/tts.py` currently uses:

```text
Daily model: ella-v1-06b
TTS host:    jetson
Harness:     /home/kosello/tts-test/scripts/run_tts.sh
```

For Jetson models, the backend invokes `ssh` and `scp` to generate bounded WAV chunks and copy them back to the NAS container.

### Verified container state

Inside the live NAS development backend container:

```text
ssh executable:  absent
scp executable:  absent
SSH config:      absent
TTS helper file: absent
JETSON_HOST:     jetson
JETSON_HARNESS:  /home/kosello/tts-test/scripts/run_tts.sh
tts_available(): true
```

The current `tts_available()` check is optimistic: it returns true when the Jetson host and harness strings are configured, even though the required transport executable and SSH configuration are not present.

The resulting generation path cannot complete and the API returns `503`.

### What is intentionally not done

No SSH key, SSH config, provider key, or OAuth credential was copied into the NAS container. No container package installation or Compose mount was added after the failure because that would cross the current scope into infrastructure and secret-handling changes.

---

## 9. Follow-up options for a separate approved task

The next implementation should choose one TTS boundary explicitly:

### Option A — Dedicated NAS-to-Jetson SSH route

- install only `openssh-client` in the backend image;
- create a dedicated non-interactive SSH identity for TTS;
- mount only that identity and its known-hosts/configuration into the development backend;
- verify `jetson` resolves from the NAS;
- verify the harness path and remote output directory;
- keep the identity out of the repository and out of production unless separately approved;
- make `tts_available()` test the actual executable and route prerequisites.

### Option B — Authenticated TTS service boundary

- expose a narrowly scoped TTS endpoint on the selected TTS host;
- keep it off public interfaces;
- authenticate NAS requests with dedicated material;
- transfer WAV output through the service;
- retain the same Django `VoiceSummary` contract.

### Option C — Development-only pre-generated audio

- keep generation disabled in NAS development;
- use existing WAV fixtures for UI acceptance;
- test the real generation path only on the machine that owns the TTS stack.

No option should be selected implicitly. The user must approve the infrastructure and credential boundary first.

---

## 10. Operational commands

### Local frontend

```bash
npm test
npm run lint
npm run build
```

### Local backend

Run from `backend/` and preserve the environment guard:

```bash
env -u PYTHONPATH .venv/bin/python manage.py check
env -u PYTHONPATH .venv/bin/python manage.py test
```

### NAS development inspection

```bash
ssh nas 'cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev && docker compose ps'
ssh nas 'cd /boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev && docker compose logs --tail=100 backend frontend'
```

### Read-only API checks

```bash
curl -i http://192.168.1.2:8003/
curl -i http://192.168.1.2:8003/api/voice/
```

Do not use the development database or media path for production operations.

---

## 11. Mobile and WireGuard access

The saved iPhone WireGuard profiles route:

```text
10.8.0.0/24
192.168.1.0/24
```

The development app is HTTP-only:

```text
http://192.168.1.2:8003/
```

If Telegram's in-app browser works but Brave does not, use the full `http://` URL. Brave may attempt HTTPS upgrades or have its own VPN/Firewall path enabled. The NAS service itself is reachable on `8003`; no production port change is involved.

---

## 12. Security and deployment rules

- Production remains untouched.
- Do not promote the audio archive or generation changes without a successful TTS acceptance test.
- Do not put provider API keys or Codex OAuth credentials in the NAS container.
- Do not copy the whole `~/.hermes` directory to the NAS.
- Keep bridge credentials dedicated and redacted in documentation.
- Keep the raw Pi bridge loopback-only.
- Do not publish the backend container port directly to the LAN.
- Keep the development database and media independent from production.
- Do not claim generation success from a successful button click alone; verify the POST response, new `VoiceSummary`, WAV URL, and player selection.

---

## 13. Final status

### Complete

- persistent player architecture;
- route-switch continuity;
- daily/story shared player;
- archive API shape;
- archive retention behavior;
- archive dropdown;
- archive selection;
- generation button wiring;
- visible generation error state;
- frontend/backend automated checks;
- development synchronization;
- documentation.

### Blocked

- actual new WAV generation from the NAS development container.

### Safe next action

Choose and approve the TTS transport boundary, then implement and verify it only on the isolated development stack. Do not promote to `:8002` until a real generation produces a new archive row and a playable WAV.

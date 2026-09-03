# Signal Desk Phase 1 — Mobile-First Reader

> **Status:** Approved for implementation on the isolated NAS development stack.
>
> **Scope:** Build the first complete vertical slice without changing production.

## Goal

Replace the current AI Knowledge Space command-center surface with a mobile-first reading experience:

```text
For You → Story Reader → Evidence → Why this? → Feedback
```

The existing Django API and data are reused initially. The frontend is rebuilt around reader-first hierarchy, progressive disclosure, and responsive behavior.

## Product contract

- Default surface: **For You**, not a map.
- Mobile is the source of truth for information hierarchy.
- Desktop enhances the same flow with split panes and optional context rails.
- AI output is labeled as brief, synthesis, interpretation, or uncertainty.
- Raw brain logs, provider identity, scores, moderation, and ingestion controls are advanced/system surfaces.
- Evidence is list-first; the graph is deferred to Explore.
- Feedback is explicit, reversible, and connected to visible confirmation.
- Production at `:8002` is not edited, restarted, or mounted.
- Development at `:8003` is the only deployment target for this phase.

## Phase 1 screens

### For You

- Contextual header with title, date, search, and profile/menu action.
- Daily briefing card with story count and estimated reading time.
- Time-budget controls: 5 min, 15 min, 30 min, Full scan.
- Sections: Must know, Worth knowing, Watch, Contested/updates.
- Human-readable signal labels instead of prominent raw scores.
- Story cards with read, listen, save, and overflow actions.
- Non-disruptive error, empty, and retry states.

### Story reader

- Full-screen route-like view on mobile; reader pane on desktop.
- Headline, source, time, category, and semantic signal labels.
- AI brief, What changed, Why it matters, Key points.
- Listen and save actions.
- Evidence summary and related developments.
- Back navigation that preserves the feed context.

### Evidence view

- Mobile bottom sheet / full-width section.
- Primary, corroborating, qualifying, and contextual source groups.
- Source name, kind, timestamp if available, excerpt placeholder where the current API has no excerpt, and external-link action.
- Graph is not loaded or rendered in Phase 1.

### Why this?

- Bottom sheet or inline disclosure.
- Explains high importance, freshness, matched interests, and related feedback using current API data.
- No unsupported causal claims.

### Feedback

- More like this, less like this, not relevant, too speculative, poor source, important but under-ranked.
- Phase 1 maps reasoned actions to the existing feedback endpoint where possible and keeps unsupported reasons client-side until the backend contract is extended.
- Confirmation includes Undo affordance and explains the immediate feed effect.

## Architecture

Create a new frontend surface under:

```text
src/app/
src/components/shell/
src/components/stories/
src/components/evidence/
src/design/
```

Keep legacy 3D/HUD components unused during Phase 1; remove them only after the new surface has passed visual and runtime verification.

Use the existing Zustand store/API for story loading, story detail data, feedback, and voice availability. Add small pure view-model helpers rather than duplicating ranking logic inside components.

## Files

### Create

- `src/design/tokens.css`
- `src/components/shell/AppShell.jsx`
- `src/components/shell/BottomNav.jsx`
- `src/components/shell/DesktopRail.jsx`
- `src/components/stories/StoryCard.jsx`
- `src/components/stories/BriefingCard.jsx`
- `src/components/stories/StoryReader.jsx`
- `src/components/evidence/EvidenceLedger.jsx`
- `src/components/evidence/WhyThisSheet.jsx`
- `src/components/feedback/FeedbackMenu.jsx`
- `src/viewModels/story.js`
- `tests/story-view-model.test.mjs`

### Modify

- `src/App.jsx`
- `src/App.css`
- `src/index.css`
- `src/api.js` only if a focused reader request is required
- `src/store.js` only for selected story, navigation, and reversible feedback UI state
- `package.json` to add a dependency-free Node test script if needed

### Defer

- Backend claims/evidence schema
- Saved/read-later persistence
- Full Explore/Atlas
- Persistent voice player
- Moderation workspace redesign
- Authentication/profile synchronization

## Test and verification strategy

1. Add pure view-model tests for signal labels, source grouping, matched-interest explanations, and feedback labels.
2. Run the new test in a failing state before implementing the helper.
3. Implement the minimal helper and rerun the test.
4. Run `npm run lint` and `npm run build`.
5. Run Django `check` and `test` unchanged.
6. Sync only development source to the NAS.
7. Verify development frontend/API/story/media endpoints at `:8003`.
8. Verify production containers and port `:8002` remain unchanged.
9. Use the browser to inspect the mobile and desktop development layouts and test the core flow.

## Acceptance criteria

- On a phone-width viewport, the initial screen has no horizontal overflow.
- The first useful story content appears without the map, 3D scene, HUD, or live stream.
- A user can open a story, read the brief, inspect evidence, open Why this?, submit feedback, and return to the feed.
- All primary controls have visible labels and touch targets of at least 44px.
- AI-generated content is explicitly labeled.
- Loading, API error, empty feed, unavailable media, and no-source states are understandable and recoverable.
- Desktop uses the same hierarchy with a rail and reader pane rather than a separate product.
- Existing backend tests remain green.
- Production remains untouched and healthy.

# Multi-Agent Collaboration Workflow (AI News Dashboard)

How multiple agent sessions (and humans) work on the same dev tree without
colliding. This is the **trunk-based + file-ownership + CI-as-reviewer**
pattern, implemented **locally** (no GitHub token needed) for this NAS repo.

## Why this matters here

Two or more sessions editing the same NAS working tree can clobber each other.
The classic failure is already visible: my deep-dive work and the "Go hunting"
feature currently sit **uncommitted in the same tree** — if both edited the
same file at once, one would silently overwrite the other. These controls make
that impossible (or at least loud).

## The three mechanisms

### 1. Tree lock (serialize sessions)

An atomic `mkdir` lock inside `.git/agent-lock`. Only one session edits the
tree at a time.

```sh
scripts/agent/tree-lock.sh acquire "deep-dive feature"
# ... do work ...
scripts/agent/tree-lock.sh release
scripts/agent/tree-lock.sh status   # who holds it
```

Stale-lock safety: if the holder process is dead, or the lock is older than
`LOCK_MAX_AGE_SECONDS` (default 3600), the lock self-breaks. `pre-commit`
warns if the tree is not locked when you commit.

### 2. Test gate (CI-as-reviewer)

The "reviewer" is the test suite, not a human approving a big diff. Before a
merge touches `main`, run both suites in the running dev containers:

```sh
scripts/agent/ci-test-gate.sh
```

Runs: backend `manage.py test` + frontend `npm test` + build. Lint is
**report-only** (the repo has pre-existing lint violations in
`src/components/QueuePanel.jsx` and backend/vendor JS that are not ours to fix
and would permanently block merges; promote lint to a hard gate only after
those are cleaned). Exits non-zero on any red hard-gate suite.

### 3. File ownership (disjoint slices)

Parallel work that touches **disjoint files** can never conflict, regardless of
branching. When splitting work across sessions, assign each session a disjoint
set of files/directories. If two sessions need the same file, serialize them
with the tree lock (or do that file in one session only).

## Hooks enforced automatically

Registered via `git config core.hooksPath` (see `install-hooks.sh`):

| Hook | Behavior |
|---|---|
| `pre-merge-commit` | **Blocks** a merge into `main` if the test gate is red. Bypass: `SKIP_GATE=1`. |
| `pre-commit` | Warns if the tree is unlocked; does **not** block WIP commits (agents commit small increments). |

To enable on a fresh checkout:

```sh
scripts/agent/install-hooks.sh
```

## Merge discipline (trunk-based)

- Work directly on `main` in **small increments**, or on a **short-lived
  branch** merged back within hours — not long-lived feature branches.
- Before merging into `main`, the `pre-merge-commit` hook runs the gate. A red
  suite blocks the merge.
- Keep `main` always deployable. Hide in-progress UI with feature flags if a
  partial feature would otherwise ship.

## When GitHub-hosted CI becomes available

**DONE (2026-09-03):** `.github/workflows/ci.yml` mirrors `scripts/agent/ci-test-gate.sh`
(backend `manage.py test` + frontend `npm test` + build) and runs on push/PR to
`main`. Branch protection on `main` **requires** the `Backend tests` and
`Frontend tests + build` checks, so a red suite blocks the merge off-box. The
NAS pushes via a git credential store (token from the Pi's `gh`). To re-verify
auth: `git push --dry-run origin <branch>` from the NAS.

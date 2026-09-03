#!/bin/sh
# ci-test-gate.sh — the "CI-as-reviewer" for this local repo.
# Runs backend + frontend test suites inside the running dev containers and
# exits non-zero if any are red. Intended as the merge gate so no branch with a
# red suite reaches main (trunk-based discipline).
#
# Usage: scripts/agent/ci-test-gate.sh
# Env overrides: AI_NEWS_DEV_ENV_FILE, DEV_PROJECT_DIR, BACKEND_CONTAINER,
# FRONTEND_CONTAINER. Set SKIP_GATE=1 to bypass explicitly.

set -u

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BEAR=0                                  # did any suite fail?

# ---- resolve dev-stack defaults -------------------------------------------------
ENV_FILE="${AI_NEWS_DEV_ENV_FILE:-/mnt/user/appdata/ai-news-dashboard-dev/secrets/dashboard.env}"
PROJECT_DIR="${DEV_PROJECT_DIR:-/boot/config/plugins/compose.manager/projects/AI-News-Dashboard-Dev}"
BACKEND="${BACKEND_CONTAINER:-ai-news-dashboard-dev-backend-1}"
FRONTEND="${FRONTEND_CONTAINER:-ai-news-dashboard-dev-frontend-1}"

step() { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

die() { echo "ci-test-gate: $*" >&2; exit 2; }

command -v docker >/dev/null 2>&1 || die "docker not found (gate runs on the NAS)"

# ---- backend ---------------------------------------------------------------
step "backend tests (in $BACKEND)"
if docker exec "$BACKEND" sh -c 'cd /app && python manage.py test -v 1' \
    >/tmp/ci-backend.log 2>&1; then
  echo "[backend] GREEN"
else
  echo "[backend] RED — see /tmp/ci-backend.log"
  BEAR=1
fi

# ---- frontend tests --------------------------------------------------------
step "frontend tests (in $FRONTEND)"
if docker exec "$FRONTEND" sh -c 'cd /workspace && npm test 2>&1 | grep -E "^(# |# tests|# pass|# fail)"; test ${PIPESTATUS[0]} -eq 0' \
    >/tmp/ci-frontend-tests.log 2>&1; then
  echo "[frontend] tests GREEN"
else
  echo "[frontend] tests RED — see /tmp/ci-frontend-tests.log"
  BEAR=1
fi

# ---- frontend lint + build -------------------------------------------------
step "frontend lint"
if docker exec "$FRONTEND" sh -c 'cd /workspace && npm run lint' \
    >/tmp/ci-frontend-lint.log 2>&1; then
  echo "[frontend] lint GREEN"
else
  echo "[frontend] lint RED — see /tmp/ci-frontend-lint.log"
  BEAR=1
fi

step "frontend build"
if docker exec "$FRONTEND" sh -c 'cd /workspace && npm run build' \
    >/tmp/ci-frontend-build.log 2>&1; then
  echo "[frontend] build GREEN"
else
  echo "[frontend] build RED — see /tmp/ci-frontend-build.log"
  BEAR=1
fi

echo
if [ "$BEAR" -eq 0 ]; then
  echo "ci-test-gate: ALL GREEN"
  exit 0
else
  echo "ci-test-gate: FAILED — fix the red suite before merging."
  exit 1
fi

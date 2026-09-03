#!/bin/sh
# tree-lock.sh — serialize access to a working tree so parallel agent sessions
# do not edit files concurrently. Uses an atomic mkdir as the lock primitive.
#
# Usage:
#   scripts/agent/tree-lock.sh acquire [reason]
#   scripts/agent/tree-lock.sh release
#   scripts/agent/tree-lock.sh status
#
# The lock is LOCAL (a directory inside .git), so it needs no remote or token.
# It persists until released or until it is older than LOCK_MAX_AGE_SECONDS
# (default 3600). NOTE: agents work across many SSH calls (fresh process each
# time), so this lock does NOT track a live PID — it is age-based only. A lock
# is considered stale (and auto-broken) once it is older than MAX_AGE, so a
# crashed session cannot lock the tree forever.
#
# Recommended identity: set AGENT_NAME so the lock records who holds it.

set -u

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$SCRIPT_DIR
while [ ! -d "$REPO_ROOT/.git" ] && [ "$REPO_ROOT" != "/" ]; do
  REPO_ROOT=$(dirname "$REPO_ROOT")
done
if [ ! -d "$REPO_ROOT/.git" ]; then
  echo "tree-lock: could not locate .git above $SCRIPT_DIR" >&2
  exit 2
fi

LOCK_DIR="$REPO_ROOT/.git/agent-lock"
MAX_AGE="${LOCK_MAX_AGE_SECONDS:-3600}"
HOLDER_NAME="${AGENT_NAME:-$(hostname 2>/dev/null || echo unknown)}"

is_fresh() {
  [ ! -d "$LOCK_DIR" ] && return 1
  TS=$(cat "$LOCK_DIR/ts" 2>/dev/null || echo 0)
  NOW=$(date +%s)
  AGE=$((NOW - TS))
  [ "$AGE" -lt "$MAX_AGE" ]
}

acquire() {
  if is_fresh; then
    HOLDER_=$(cat "$LOCK_DIR/holder" 2>/dev/null || echo '?')
    REASON_=$(cat "$LOCK_DIR/reason" 2>/dev/null || echo '?')
    ACQ=$(cat "$LOCK_DIR/acquired_at" 2>/dev/null || echo '?')
    echo "tree-lock: DENIED — tree locked by '$HOLDER_' since $ACQ: $REASON_" >&2
    echo "tree-lock:   (stale after ${MAX_AGE}s; run 'scripts/agent/tree-lock.sh status' or remove $LOCK_DIR to override)" >&2
    exit 1
  fi
  # Stale or absent: (re)acquire.
  rm -rf "$LOCK_DIR"
  mkdir "$LOCK_DIR" || { echo "tree-lock: could not create $LOCK_DIR" >&2; exit 1; }
  echo "$HOLDER_NAME" > "$LOCK_DIR/holder"
  date +%s > "$LOCK_DIR/ts"
  date -Is > "$LOCK_DIR/acquired_at"
  printf '%s' "${1:-agent session}" > "$LOCK_DIR/reason"
  echo "tree-lock: acquired by $HOLDER_NAME: ${1:-agent session}"
}

release() {
  if [ ! -d "$LOCK_DIR" ]; then
    echo "tree-lock: no lock held"
    exit 0
  fi
  rm -rf "$LOCK_DIR"
  echo "tree-lock: released (by $HOLDER_NAME)"
}

status() {
  if [ ! -d "$LOCK_DIR" ]; then
    echo "tree-lock: unlocked"
    exit 0
  fi
  echo "tree-lock: LOCKED by $(cat "$LOCK_DIR/holder" 2>/dev/null || echo '?')"
  echo "   acquired: $(cat "$LOCK_DIR/acquired_at" 2>/dev/null || echo '?')"
  echo "   reason:   $(cat "$LOCK_DIR/reason" 2>/dev/null || echo '?')"
  echo "   (auto-stale after ${MAX_AGE}s)"
  exit 0
}

case "${1:-}" in
  acquire) acquire "${2:-}" ;;
  release) release ;;
  status)  status ;;
  *) echo "usage: $0 {acquire [reason] | release | status}" >&2; exit 2 ;;
esac

#!/bin/sh
# install-hooks.sh — register the agent collaboration hooks for this checkout.
# Sets git core.hooksPath to scripts/agent/hooks so the gate + lock hooks are
# active on THIS working tree (each fresh checkout must run this once).

set -u
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$SCRIPT_DIR
while [ ! -d "$REPO_ROOT/.git" ] && [ "$REPO_ROOT" != "/" ]; do
  REPO_ROOT=$(dirname "$REPO_ROOT")
done
if [ ! -d "$REPO_ROOT/.git" ]; then
  echo "install-hooks: could not locate .git above $SCRIPT_DIR" >&2
  exit 2
fi

HOOKS_DIR="$REPO_ROOT/scripts/agent/hooks"
for h in pre-commit pre-merge-commit; do
  if [ -f "$HOOKS_DIR/$h" ]; then
    chmod +x "$HOOKS_DIR/$h" || true
  else
    echo "install-hooks: missing hook file $HOOKS_DIR/$h" >&2
  fi
done

git -C "$REPO_ROOT" config core.hooksPath "$HOOKS_DIR"
echo "install-hooks: core.hooksPath -> $HOOKS_DIR"
echo "install-hooks: verify with 'git config --get core.hooksPath'"

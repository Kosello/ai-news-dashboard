#!/bin/sh
# Restart dev-stack containers whose Docker healthcheck reports unhealthy.
# Docker's restart policy alone never acts on health status; this closes that gap.
LOG=/mnt/user/appdata/ai-news-dashboard-dev/cron.log
STAMP=$(date -u +%Y-%m-%dT%H:%M:%SZ)

cd /mnt/user/appdata/ai-news-dashboard-dev/source || exit 1

for C in $(docker ps --filter label=com.docker.compose.project=ai-news-dashboard-dev --format '{{.Names}}'); do
  STATUS=$(docker inspect --format '{{.State.Health.Status}}' "$C" 2>/dev/null)
  if [ "$STATUS" = "unhealthy" ]; then
    echo "$STAMP watchdog: restarting unhealthy $C" >> "$LOG"
    docker restart "$C" >> "$LOG" 2>&1
  fi
done

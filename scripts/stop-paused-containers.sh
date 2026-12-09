#!/usr/bin/env bash
set -euo pipefail

containers=$(docker ps \
    --filter status=paused \
    --format '{{.ID}} {{.Names}}')

if [[ -z "$containers" ]]; then
    echo "No paused Docker containers found."
    exit 0
fi

failed=0
stopped=0

while read -r id name; do
    echo "Stopping paused container: $name"

    if docker unpause "$id" >/dev/null &&
        docker stop "$id" >/dev/null; then
        echo "Stopped: $name"
        stopped=$((stopped + 1))
    else
        echo "ERROR: Failed to stop $name" >&2
        failed=1
    fi
done <<< "$containers"

echo "Stopped containers: $stopped"
exit "$failed"

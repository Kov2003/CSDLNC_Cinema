#!/bin/sh
set -eu

info=$(REDISCLI_AUTH="$REDIS_ADMIN_PASSWORD" redis-cli -e --raw --user cinema_admin INFO replication)
info=$(printf '%s\n' "$info" | tr -d '\r')

role=$(printf '%s\n' "$info" | sed -n 's/^role://p')

case "$role" in
    master) ;;
    slave)
        printf '%s\n' "$info" | grep -Fxq 'master_link_status:up'
        printf '%s\n' "$info" | grep -Fxq 'master_sync_in_progress:0'
        ;;
    *) exit 1 ;;
esac

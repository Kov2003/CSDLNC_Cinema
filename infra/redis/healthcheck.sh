#!/bin/sh
set -eu

info=$(REDISCLI_AUTH="$REDIS_ADMIN_PASSWORD" redis-cli -e --raw --user cinema_admin INFO replication)
info=$(printf '%s\n' "$info" | tr -d '\r')

case "$REDIS_ROLE" in
    primary)
        printf '%s\n' "$info" | grep -Fxq 'role:master'
        ;;
    replica)
        printf '%s\n' "$info" | grep -Fxq 'role:slave'
        printf '%s\n' "$info" | grep -Fxq 'master_link_status:up'
        printf '%s\n' "$info" | grep -Fxq 'master_sync_in_progress:0'
        ;;
    *) exit 1 ;;
esac

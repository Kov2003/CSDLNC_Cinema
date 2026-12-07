#!/bin/sh
set -eu
export LC_ALL=C

validate_password() {
    case "$2" in
        ''|*[!A-Za-z0-9_-]*)
            printf '%s must contain only letters, digits, underscores or hyphens.\n' "$1" >&2
            exit 1
            ;;
    esac
    if [ "${#2}" -lt 32 ]; then
        printf '%s must be at least 32 characters.\n' "$1" >&2
        exit 1
    fi
}

validate_password REDIS_ADMIN_PASSWORD "$REDIS_ADMIN_PASSWORD"
validate_password REDIS_REPLICATION_PASSWORD "$REDIS_REPLICATION_PASSWORD"
if [ -n "${REDIS_HEALTH_PASSWORD:-}" ]; then
    validate_password REDIS_HEALTH_PASSWORD "$REDIS_HEALTH_PASSWORD"
fi
if [ "$REDIS_ROLE" = primary ] && [ -n "${REDIS_APP_PASSWORD:-}" ]; then
    validate_password REDIS_APP_PASSWORD "$REDIS_APP_PASSWORD"
fi

case "$REDIS_ROLE" in
    primary) ;;
    replica)
        case "$REDIS_UPSTREAM_HOST" in
            ''|-*|*[!A-Za-z0-9.-]*)
                echo 'REDIS_UPSTREAM_HOST must be a DNS name or IPv4 address.' >&2
                exit 1
                ;;
        esac
        case "$REDIS_UPSTREAM_PORT" in
            ''|*[!0-9]*)
                echo 'REDIS_UPSTREAM_PORT must be a TCP port from 1 to 65535.' >&2
                exit 1
                ;;
        esac
        if [ "${#REDIS_UPSTREAM_PORT}" -gt 5 ] ||
            [ "$REDIS_UPSTREAM_PORT" -lt 1 ] ||
            [ "$REDIS_UPSTREAM_PORT" -gt 65535 ]; then
            echo 'REDIS_UPSTREAM_PORT must be a TCP port from 1 to 65535.' >&2
            exit 1
        fi
        ;;
    *)
        echo 'REDIS_ROLE must be primary or replica.' >&2
        exit 1
        ;;
esac

umask 077
config_dir=/run/cinemabooking
config_file="$config_dir/redis.conf"
{
    printf '%s\n' 'bind 0.0.0.0' 'protected-mode yes' 'dir /data' 'appendonly yes'
    printf '%s\n' 'user default reset'
    printf 'user cinema_admin on >%s ~* &* +@all\n' "$REDIS_ADMIN_PASSWORD"
    if [ -n "${REDIS_HEALTH_PASSWORD:-}" ]; then
        printf 'user cinema_health on >%s +ping +info\n' "$REDIS_HEALTH_PASSWORD"
    fi
    if [ "$REDIS_ROLE" = primary ]; then
        printf 'user cinema_repl on >%s +psync +replconf +ping\n' "$REDIS_REPLICATION_PASSWORD"
        if [ -n "${REDIS_APP_PASSWORD:-}" ]; then
            printf 'user cinema_api on >%s ~hold:* ~cache:movies:* +ping +eval +exists +set +get +mget +del\n' "$REDIS_APP_PASSWORD"
        fi
    else
        printf 'replicaof %s %s\n' "$REDIS_UPSTREAM_HOST" "$REDIS_UPSTREAM_PORT"
        printf 'masteruser cinema_repl\nmasterauth %s\n' "$REDIS_REPLICATION_PASSWORD"
        printf '%s\n' 'replica-read-only yes' 'replica-serve-stale-data no'
    fi
} > "$config_file"

# The official entrypoint prepares /data and runs Redis as the redis user.
chown redis:redis "$config_dir" "$config_file"
exec docker-entrypoint.sh redis-server "$config_file"

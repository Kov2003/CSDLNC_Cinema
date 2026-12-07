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

validate_host() {
    case "$2" in
        ''|-*|*[!A-Za-z0-9.-]*)
            printf '%s must be a DNS name or IPv4 address.\n' "$1" >&2
            exit 1
            ;;
    esac
}

validate_port() {
    case "$2" in
        ''|*[!0-9]*)
            printf '%s must be a TCP port from 1 to 65535.\n' "$1" >&2
            exit 1
            ;;
    esac
    if [ "${#2}" -gt 5 ] || [ "$2" -lt 1 ] || [ "$2" -gt 65535 ]; then
        printf '%s must be a TCP port from 1 to 65535.\n' "$1" >&2
        exit 1
    fi
}

validate_password REDIS_ADMIN_PASSWORD "$REDIS_ADMIN_PASSWORD"
validate_password REDIS_REPLICATION_PASSWORD "$REDIS_REPLICATION_PASSWORD"
validate_password REDIS_APP_PASSWORD "${REDIS_APP_PASSWORD:-}"
validate_password REDIS_HEALTH_PASSWORD "${REDIS_HEALTH_PASSWORD:-}"
validate_password REDIS_SENTINEL_PASSWORD "${REDIS_SENTINEL_PASSWORD:-}"
validate_host REDIS_ANNOUNCE_HOST "${REDIS_ANNOUNCE_HOST:-}"
validate_port REDIS_ANNOUNCE_PORT "${REDIS_ANNOUNCE_PORT:-}"

config_file=/data/redis-ha.conf
upstream_host=
upstream_port=
case "$REDIS_ROLE" in
    primary) ;;
    replica)
        upstream_host=$REDIS_UPSTREAM_HOST
        upstream_port=$REDIS_UPSTREAM_PORT
        ;;
    *)
        echo 'REDIS_ROLE must be primary or replica.' >&2
        exit 1
        ;;
esac

if [ -f "$config_file" ]; then
    # Sentinel's CONFIG REWRITE records replicaof after role changes.
    upstream_host=$(awk '$1 == "replicaof" {print $2; exit}' "$config_file")
    upstream_port=$(awk '$1 == "replicaof" {print $3; exit}' "$config_file")
elif [ "$REDIS_ROLE" = replica ]; then
    validate_host REDIS_UPSTREAM_HOST "$upstream_host"
    validate_port REDIS_UPSTREAM_PORT "$upstream_port"
fi

umask 077
next_config=$(mktemp /data/redis-ha.conf.XXXXXX)
trap 'rm -f "$next_config"' 0
{
    printf '%s\n' 'bind 0.0.0.0' 'protected-mode yes' 'dir /data' 'appendonly yes'
    printf '%s\n' 'user default reset'
    printf 'user cinema_admin on >%s ~* resetchannels +@all\n' "$REDIS_ADMIN_PASSWORD"
    printf 'user cinema_sentinel on >%s resetchannels &__sentinel__:hello +multi +slaveof +ping +exec +subscribe +config|rewrite +role +publish +info +client|setname +client|kill +script|kill\n' "$REDIS_SENTINEL_PASSWORD"
    printf 'user cinema_health on >%s +ping +info\n' "$REDIS_HEALTH_PASSWORD"
    printf 'user cinema_repl on >%s +psync +replconf +ping\n' "$REDIS_REPLICATION_PASSWORD"
    printf 'user cinema_api on >%s ~hold:* ~cache:movies:* +ping +eval +exists +set +get +mget +del\n' "$REDIS_APP_PASSWORD"
    printf 'replica-announce-ip %s\nreplica-announce-port %s\n' "$REDIS_ANNOUNCE_HOST" "$REDIS_ANNOUNCE_PORT"
    printf 'masteruser cinema_repl\nmasterauth %s\n' "$REDIS_REPLICATION_PASSWORD"
    printf '%s\n' 'replica-read-only yes' 'replica-serve-stale-data no'
    if [ -n "$upstream_host" ]; then
        printf 'replicaof %s %s\n' "$upstream_host" "$upstream_port"
    fi
} > "$next_config"

# The official entrypoint prepares /data and runs Redis as the redis user.
chown redis:redis /data "$next_config"
mv -f "$next_config" "$config_file"
trap - 0
exec docker-entrypoint.sh redis-server "$config_file"

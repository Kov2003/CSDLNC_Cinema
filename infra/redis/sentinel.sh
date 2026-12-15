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

validate_endpoint() {
    case "$2" in
        ''|-*|*[!A-Za-z0-9.-]*)
            printf '%s host must be a DNS name or IPv4 address.\n' "$1" >&2
            exit 1
            ;;
    esac
    case "$3" in
        ''|*[!0-9]*)
            printf '%s port must be a TCP port from 1 to 65535.\n' "$1" >&2
            exit 1
            ;;
    esac
    if [ "${#3}" -gt 5 ] || [ "$3" -lt 1 ] || [ "$3" -gt 65535 ]; then
        printf '%s port must be a TCP port from 1 to 65535.\n' "$1" >&2
        exit 1
    fi
}

validate_password REDIS_SENTINEL_PASSWORD "${REDIS_SENTINEL_PASSWORD:-}"
validate_password REDIS_HEALTH_PASSWORD "${REDIS_HEALTH_PASSWORD:-}"
validate_endpoint REDIS_SENTINEL_PRIMARY "${REDIS_SENTINEL_PRIMARY_HOST:-}" "${REDIS_SENTINEL_PRIMARY_PORT:-}"
validate_endpoint REDIS_SENTINEL_ANNOUNCE "${REDIS_SENTINEL_ANNOUNCE_HOST:-}" "${REDIS_SENTINEL_ANNOUNCE_PORT:-}"

umask 077
data_dir=${REDIS_DATA_DIR:-/var/lib/cinemabooking/sentinel}
config_file=$data_dir/sentinel.conf
down_after=${REDIS_SENTINEL_DOWN_AFTER_MS:-5000}
case "$down_after" in
    ''|*[!0-9]*) echo 'REDIS_SENTINEL_DOWN_AFTER_MS must be a number of milliseconds.' >&2; exit 1 ;;
esac
if [ ! -e "$config_file" ]; then
    # Keep Sentinel's elected primary, epochs and known peers on subsequent starts.
    next_config=$(mktemp "$data_dir/sentinel.conf.XXXXXX")
    trap 'rm -f "$next_config"' 0
    {
        printf '%s\n' 'bind 0.0.0.0' 'protected-mode yes'
        printf 'port %s\ndir %s\n' "$REDIS_SENTINEL_ANNOUNCE_PORT" "$data_dir"
        printf '%s\n' 'user default reset'
        printf 'user cinema_sentinel on >%s &* +@all\n' "$REDIS_SENTINEL_PASSWORD"
        printf 'user cinema_health on >%s +auth +client|getname +client|id +client|setname +command +hello +ping +role +sentinel|get-master-addr-by-name +sentinel|master +sentinel|myid +sentinel|replicas +sentinel|sentinels +sentinel|masters +sentinel|ckquorum\n' "$REDIS_HEALTH_PASSWORD"
        printf 'sentinel sentinel-user cinema_sentinel\nsentinel sentinel-pass %s\n' "$REDIS_SENTINEL_PASSWORD"
        printf '%s\n' 'sentinel resolve-hostnames yes' 'sentinel announce-hostnames yes'
        printf 'sentinel announce-ip %s\nsentinel announce-port %s\n' "$REDIS_SENTINEL_ANNOUNCE_HOST" "$REDIS_SENTINEL_ANNOUNCE_PORT"
        printf 'sentinel monitor cinema-redis %s %s 2\n' "$REDIS_SENTINEL_PRIMARY_HOST" "$REDIS_SENTINEL_PRIMARY_PORT"
        printf 'sentinel auth-user cinema-redis cinema_sentinel\nsentinel auth-pass cinema-redis %s\n' "$REDIS_SENTINEL_PASSWORD"
        printf 'sentinel down-after-milliseconds cinema-redis %s\n' "$down_after"
        printf '%s\n' 'sentinel failover-timeout cinema-redis 30000'
    } > "$next_config"
    mv -f "$next_config" "$config_file"
    trap - 0
fi

exec redis-server "$config_file" --sentinel

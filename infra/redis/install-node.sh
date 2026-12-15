#!/bin/sh
# Install the CinemaBooking Redis services inside Ubuntu WSL (Ubuntu 24.04 recommended).
#
#   sudo sh infra/redis/install-node.sh M1            # Sentinel 1
#   sudo sh infra/redis/install-node.sh M3            # Redis Primary + Sentinel 2
#   sudo sh infra/redis/install-node.sh M4            # Redis Replica + Sentinel 3
#   sudo sh infra/redis/install-node.sh M3 --reset    # forget the saved role and failover state
#
# Run it from the repository (for example /mnt/d/.../cinema). It reads the shared .env at the
# repository root, or the file named by CINEMA_ENV_FILE. Running it again applies a changed .env.
set -eu

usage() {
    echo 'Usage: sudo sh infra/redis/install-node.sh M1|M3|M4 [--reset]' >&2
    exit 1
}

machine=${1:-}
reset=${2:-}
case "$machine" in M1|M3|M4) ;; *) usage ;; esac
case "$reset" in ''|--reset) ;; *) usage ;; esac

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run with sudo.' >&2
    exit 1
fi
if [ ! -d /run/systemd/system ]; then
    cat >&2 <<'EOF'
systemd is not running in this WSL distribution. Add these lines to /etc/wsl.conf:
    [boot]
    systemd=true
then run "wsl --shutdown" in Windows, open Ubuntu again and retry.
EOF
    exit 1
fi

script_dir=$(cd "$(dirname "$0")" && pwd)
env_file=${CINEMA_ENV_FILE:-$script_dir/../../.env}
if [ ! -f "$env_file" ]; then
    echo "Missing $env_file. Copy the shared .env into the repository root." >&2
    exit 1
fi

# .env is edited on Windows: drop carriage returns, then let the shell expand ${M3_WSL_IP} etc.
clean_env=$(mktemp)
trap 'rm -f "$clean_env"' 0
tr -d '\r' < "$env_file" > "$clean_env"
set +u
set -a
. "$clean_env"
set +a
set -u

setting() {
    eval "value=\${$1:-}"
    if [ -z "$value" ]; then
        echo "Set $1 in $env_file." >&2
        exit 1
    fi
    printf '%s' "$value"
}

# A failing $(setting ...) inside a here-document does not stop the script, so check first.
require() {
    for name in "$@"; do
        setting "$name" >/dev/null
    done
}

# --- Redis binaries ------------------------------------------------------------------------
if ! command -v redis-server >/dev/null 2>&1; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y redis-server
fi
major=$(redis-server --version | sed -n 's/.* v=\([0-9]*\)\..*/\1/p')
if [ "${major:-0}" -lt 7 ]; then
    echo "Redis 7 or newer is required, found: $(redis-server --version). Use Ubuntu 24.04." >&2
    exit 1
fi
# The package's own instance would take port 6379.
systemctl disable --now redis-server.service >/dev/null 2>&1 || true

install -d -m 755 /opt/cinemabooking/redis
install -m 755 "$script_dir/start.sh" "$script_dir/sentinel.sh" /opt/cinemabooking/redis/
install -d -m 755 /var/lib/cinemabooking
install -d -m 700 -o redis -g redis /var/lib/cinemabooking/redis /var/lib/cinemabooking/sentinel
install -d -m 700 /etc/cinemabooking
if [ "$reset" = --reset ]; then
    systemctl stop cinema-redis.service cinema-sentinel.service >/dev/null 2>&1 || true
    rm -f /var/lib/cinemabooking/redis/redis-ha.conf /var/lib/cinemabooking/sentinel/sentinel.conf
    echo 'Saved Redis role and Sentinel state removed.'
fi

check_address() {
    if command -v tailscale >/dev/null 2>&1; then
        own=$(tailscale ip -4 2>/dev/null || true)
        if [ -n "$own" ] && [ "$own" != "$1" ]; then
            echo "Warning: $2 is $1 in .env, but this WSL's Tailscale address is $own." >&2
        fi
    else
        echo 'Warning: Tailscale is not installed in this WSL. Other machines cannot reach it.' >&2
    fi
}

write_unit() {
    name=$1
    description=$2
    script=$3
    cat > "/etc/systemd/system/$name.service" <<EOF
[Unit]
Description=$description
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
User=redis
Group=redis
EnvironmentFile=/etc/cinemabooking/$name.env
ExecStart=/bin/sh /opt/cinemabooking/redis/$script
Restart=always
RestartSec=2
LimitNOFILE=10032

[Install]
WantedBy=multi-user.target
EOF
}

install_redis() {
    role=$1
    prefix=$2
    require "${prefix}_CLIENT_HOST" "${prefix}_HOST_PORT" "${prefix}_PASSWORD" REDIS_REPLICATION_PASSWORD \
        REDIS_APP_PASSWORD REDIS_HEALTH_PASSWORD REDIS_SENTINEL_PASSWORD REDIS_UPSTREAM_HOST REDIS_UPSTREAM_PORT
    host=$(setting "${prefix}_CLIENT_HOST")
    port=$(setting "${prefix}_HOST_PORT")
    check_address "$host" "${prefix}_CLIENT_HOST"
    umask 077
    cat > /etc/cinemabooking/cinema-redis.env <<EOF
REDIS_ROLE=$role
REDIS_DATA_DIR=/var/lib/cinemabooking/redis
REDIS_ADMIN_PASSWORD=$(setting "${prefix}_PASSWORD")
REDIS_REPLICATION_PASSWORD=$(setting REDIS_REPLICATION_PASSWORD)
REDIS_APP_PASSWORD=$(setting REDIS_APP_PASSWORD)
REDIS_HEALTH_PASSWORD=$(setting REDIS_HEALTH_PASSWORD)
REDIS_SENTINEL_PASSWORD=$(setting REDIS_SENTINEL_PASSWORD)
REDIS_ANNOUNCE_HOST=$host
REDIS_ANNOUNCE_PORT=$port
REDIS_UPSTREAM_HOST=$(setting REDIS_UPSTREAM_HOST)
REDIS_UPSTREAM_PORT=$(setting REDIS_UPSTREAM_PORT)
EOF
    umask 022
    write_unit cinema-redis "CinemaBooking Redis $role" start.sh
    systemctl daemon-reload
    systemctl enable cinema-redis.service >/dev/null
    systemctl restart cinema-redis.service
}

install_sentinel() {
    index=$1
    require "REDIS_SENTINEL_${index}_HOST" "REDIS_SENTINEL_${index}_PORT" REDIS_SENTINEL_PASSWORD \
        REDIS_HEALTH_PASSWORD REDIS_PRIMARY_CLIENT_HOST REDIS_PRIMARY_HOST_PORT
    host=$(setting "REDIS_SENTINEL_${index}_HOST")
    check_address "$host" "REDIS_SENTINEL_${index}_HOST"
    umask 077
    cat > /etc/cinemabooking/cinema-sentinel.env <<EOF
REDIS_DATA_DIR=/var/lib/cinemabooking/sentinel
REDIS_SENTINEL_PASSWORD=$(setting REDIS_SENTINEL_PASSWORD)
REDIS_HEALTH_PASSWORD=$(setting REDIS_HEALTH_PASSWORD)
REDIS_SENTINEL_PRIMARY_HOST=$(setting REDIS_PRIMARY_CLIENT_HOST)
REDIS_SENTINEL_PRIMARY_PORT=$(setting REDIS_PRIMARY_HOST_PORT)
REDIS_SENTINEL_ANNOUNCE_HOST=$host
REDIS_SENTINEL_ANNOUNCE_PORT=$(setting "REDIS_SENTINEL_${index}_PORT")
REDIS_SENTINEL_DOWN_AFTER_MS=${REDIS_SENTINEL_DOWN_AFTER_MS:-5000}
EOF
    umask 022
    write_unit cinema-sentinel "CinemaBooking Redis Sentinel $index" sentinel.sh
    systemctl daemon-reload
    systemctl enable cinema-sentinel.service >/dev/null
    systemctl restart cinema-sentinel.service
}

case "$machine" in
    M1)
        systemctl disable --now cinema-redis.service >/dev/null 2>&1 || true
        install_sentinel 1
        services=cinema-sentinel
        ;;
    M3)
        install_redis primary REDIS_PRIMARY
        install_sentinel 2
        services='cinema-redis cinema-sentinel'
        ;;
    M4)
        install_redis replica REDIS_REPLICA
        install_sentinel 3
        services='cinema-redis cinema-sentinel'
        ;;
esac

sleep 2
for service in $services; do
    if systemctl is-active --quiet "$service"; then
        echo "$service: running"
    else
        echo "$service: FAILED. See: journalctl -u $service -n 50" >&2
    fi
done
echo 'Keep one Ubuntu window open while the system runs, for example:'
echo "    journalctl -f$(for service in $services; do printf ' -u %s' "$service"; done)"

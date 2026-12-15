"""Check that every CinemaBooking node is reachable over Tailscale and correctly configured.

    python scripts/preflight.py          # full check, run on M1 inside the project venv
    python scripts/preflight.py --tcp    # ports only; needs nothing beyond Python and .env

Exit code 1 means at least one check failed.
"""

import argparse
import os
from pathlib import Path
import re
import socket
import sys
import time


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SENTINEL_SERVICE = "cinema-redis"


def load_env(path):
    """Read .env with ${VAR} expansion, without python-dotenv, for --tcp on bare machines."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
        if match:
            values[match[1]] = re.sub(
                r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", lambda ref: values.get(ref[1], ""), match[2].strip()
            )
    return {**values, **os.environ}


def endpoints(settings):
    def get(name, default=""):
        return settings.get(name) or default

    return [
        ("PostgreSQL A (M1)", "pg-a", get("POSTGRES_A_CLIENT_HOST"), get("POSTGRES_A_HOST_PORT", "5432")),
        ("PostgreSQL B (M2)", "pg-b", get("POSTGRES_B_CLIENT_HOST"), get("POSTGRES_B_HOST_PORT", "5432")),
        ("Redis Primary (M3)", "redis-primary", get("REDIS_PRIMARY_CLIENT_HOST"), get("REDIS_PRIMARY_HOST_PORT", "6379")),
        ("Redis Replica (M4)", "redis-replica", get("REDIS_REPLICA_CLIENT_HOST"), get("REDIS_REPLICA_HOST_PORT", "6379")),
        *(
            (f"Sentinel {index} (M{machine})", f"sentinel-{index}", get(f"REDIS_SENTINEL_{index}_HOST"),
             get(f"REDIS_SENTINEL_{index}_PORT", "26379"))
            for index, machine in ((1, 1), (2, 3), (3, 4))
        ),
    ]


def tcp(host, port):
    started = time.perf_counter()
    with socket.create_connection((host, int(port)), timeout=4):
        pass
    return (time.perf_counter() - started) * 1000


def check_postgres(settings, node):
    from scripts import db

    with db.connect(settings, node) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        encoding = conn.execute(
            "SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = current_database()"
        ).fetchone()[0]
        if encoding != "UTF8":
            raise ValueError(f"database encoding is {encoding}, expected UTF8")
        if conn.execute("SELECT to_regclass('cinema.branch_node')").fetchone()[0] is None:
            return f"PostgreSQL {version}, UTF8, not migrated yet"
        db.check_branch(conn, node)
        detail = f"PostgreSQL {version}, branch {db.BRANCHES[node][0]}"
        if node == "a" and conn.execute(
            "SELECT 1 FROM pg_foreign_server WHERE srvname = 'cinema_hcm'"
        ).fetchone():
            conn.execute("SET LOCAL ROLE cinema_report")
            remote = conn.execute("SELECT code FROM cinema_remote.branch_node").fetchone()
            detail += f", FDW to {remote[0]} OK"
        return detail


def check_redis(settings, host, port, sentinel):
    from redis import Redis

    from backend.redis_store import connection_options

    client = Redis(host=host, port=int(port), **connection_options(settings, "cinema_health", "REDIS_HEALTH_PASSWORD"))
    try:
        if sentinel:
            primary = client.sentinel_get_master_addr_by_name(SENTINEL_SERVICE)
            quorum = client.execute_command("SENTINEL", "CKQUORUM", SENTINEL_SERVICE)
            return f"primary at {primary[0]}:{primary[1]}; {quorum}"
        info = client.info("replication")
        detail = f"role {info['role']}"
        if info["role"] == "slave":
            detail += f", upstream {info.get('master_host')}:{info.get('master_port')} link {info.get('master_link_status')}"
            if info.get("master_link_status") != "up":
                raise ValueError(detail)
        else:
            detail += f", {info.get('connected_slaves', 0)} replica(s)"
        return detail
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=Path, default=Path(os.environ.get("CINEMA_ENV_FILE", ROOT / ".env")))
    parser.add_argument("--tcp", action="store_true", help="only test that the ports are reachable")
    args = parser.parse_args()
    if not args.env_file.exists():
        parser.exit(1, f"Missing {args.env_file}.\n")
    settings = load_env(args.env_file)
    if not args.tcp:
        from scripts import db

        settings = db.load_settings(args.env_file)

    failed = False
    for label, kind, host, port in endpoints(settings):
        if not host:
            print(f"FAIL  {label:<20} address not set in .env")
            failed = True
            continue
        try:
            latency = tcp(host, port)
            detail = ""
            if not args.tcp:
                if kind.startswith("pg-"):
                    detail = check_postgres(settings, kind[-1])
                else:
                    detail = check_redis(settings, host, port, kind.startswith("sentinel"))
        except Exception as error:  # noqa: BLE001 - every failure is reported, not raised
            message = str(error).splitlines()[0] if str(error) else type(error).__name__
            for name, value in settings.items():
                if name.endswith(("_PASSWORD", "_SECRET")) and value:
                    message = message.replace(value, "[redacted]")
            print(f"FAIL  {label:<20} {host}:{port}  {message}")
            failed = True
            continue
        print(f"OK    {label:<20} {host}:{port}  {latency:6.1f} ms  {detail}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

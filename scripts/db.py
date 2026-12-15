"""Run CinemaBooking's PostgreSQL migrations, seed and reporting tools."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
import psycopg
from psycopg import sql


ROOT = Path(__file__).resolve().parent.parent
DATABASE_DIR = ROOT / "database"
BRANCHES = {
    "a": ("CT", "cinema_can_tho", 5432),
    "b": ("HCM", "cinema_hcm", 5432),
}
API_GRANTS = """
    GRANT SELECT ON cinema.users, cinema.movies, cinema.cinemas, cinema.rooms, cinema.seats, cinema.showtimes,
                    cinema.effective_showtime_seats, cinema.local_showtimes, cinema.local_bookings,
                    cinema.movie_cache_version, cinema.showtime_seats, cinema.holds,
                    cinema.bookings, cinema.booking_details, cinema.payments TO cinema_api;
    GRANT UPDATE (status, hold_token, hold_expires_at, hold_user_id) ON cinema.showtime_seats
        TO cinema_api;
    GRANT UPDATE (canceled_at) ON cinema.holds TO cinema_api;
    GRANT INSERT ON cinema.holds, cinema.bookings, cinema.booking_details, cinema.payments
        TO cinema_api;
    GRANT INSERT (room_id, movie_id, starts_at, ends_at),
          UPDATE (room_id, movie_id, starts_at, ends_at, canceled_at) ON cinema.showtimes TO cinema_api;
    GRANT INSERT (showtime_id, seat_id, room_id, price_vnd), UPDATE (price_vnd), DELETE
        ON cinema.showtime_seats TO cinema_api;
"""
LOGINS = {
    "a": {
        "catalog": ("cinema_catalog_reader", "POSTGRES_A_CATALOG_PASSWORD", """
            GRANT SELECT ON cinema.movies, cinema.users TO cinema_catalog_reader;
        """),
        "report": ("cinema_report", "POSTGRES_A_REPORT_PASSWORD", """
            GRANT SELECT ON cinema.local_showtimes, cinema.local_bookings TO cinema_report;
            GRANT SELECT (id, title) ON cinema.movies TO cinema_report;
        """),
        "api": ("cinema_api", "POSTGRES_A_API_PASSWORD", API_GRANTS + """
            GRANT SELECT ON cinema.user_credentials TO cinema_api;
            GRANT INSERT (title, synopsis, duration_minutes),
                  UPDATE (title, synopsis, duration_minutes, is_active) ON cinema.movies TO cinema_api;
            GRANT INSERT (email, display_name), UPDATE (email, display_name, is_active)
                ON cinema.users TO cinema_api;
            GRANT INSERT (user_id, password_hash), UPDATE (password_hash)
                ON cinema.user_credentials TO cinema_api;
        """),
    },
    "b": {
        "catalog": ("cinema_catalog_writer", "POSTGRES_B_CATALOG_PASSWORD", """
            GRANT SELECT, INSERT ON cinema.movies, cinema.users TO cinema_catalog_writer;
            GRANT UPDATE (title, synopsis, duration_minutes, is_active)
                ON cinema.movies TO cinema_catalog_writer;
            GRANT UPDATE (email, display_name, role, is_active)
                ON cinema.users TO cinema_catalog_writer;
        """),
        "fdw": ("cinema_fdw_reader", "POSTGRES_B_FDW_PASSWORD", """
            GRANT SELECT ON cinema.local_showtimes, cinema.local_bookings TO cinema_fdw_reader;
        """),
        "api": ("cinema_api", "POSTGRES_B_API_PASSWORD", API_GRANTS),
    },
}

REPORTS = {
    "showtimes": """
        SELECT showtime_id, branch_code, cinema_name, room_name, movie_id, movie_title,
               starts_at, ends_at
        FROM {showtimes}
        ORDER BY starts_at, branch_code, showtime_id
    """,
    "revenue": """
        SELECT branch_code, COUNT(*) AS bookings, SUM(tickets_sold) AS tickets_sold,
               SUM(amount_vnd) AS revenue_vnd
        FROM {bookings}
        GROUP BY branch_code
        ORDER BY branch_code
    """,
    "movie-ranking": """
        SELECT b.movie_id, m.title, SUM(b.tickets_sold) AS tickets_sold,
               SUM(b.amount_vnd) AS revenue_vnd
        FROM {bookings} AS b
        JOIN cinema.movies AS m ON m.id = b.movie_id
        GROUP BY b.movie_id, m.title
        ORDER BY tickets_sold DESC, b.movie_id
    """,
    "history": """
        SELECT booking_id, branch_code, showtime_id, movie_id, confirmed_at,
               paid_at, tickets_sold, amount_vnd
        FROM {bookings}
        WHERE user_id = %s
        ORDER BY confirmed_at DESC, booking_id
    """,
}


def load_settings(path=ROOT / ".env"):
    return {**dotenv_values(path, encoding="utf-8-sig"), **os.environ}


def require(settings, name):
    value = settings.get(name)
    if not value:
        raise ValueError(f"Set {name} in the environment or .env file.")
    return value


def port(settings, name, default):
    value = settings.get(name) or str(default)
    if not value.isascii() or not value.isdecimal() or len(value) > 5 or not 1 <= int(value) <= 65535:
        raise ValueError(f"{name} must be a TCP port from 1 to 65535.")
    return int(value)


def connection_options(settings, node, purpose="admin"):
    _, database, default_port = BRANCHES[node]
    prefix = f"POSTGRES_{node.upper()}"
    if purpose == "admin":
        username = settings.get(f"{prefix}_USER") or "cinema_admin"
        password_field = f"{prefix}_PASSWORD"
    else:
        username, password_field, _ = LOGINS[node][purpose]
    return dict(
        host=settings.get(f"{prefix}_CLIENT_HOST") or "127.0.0.1",
        port=port(settings, f"{prefix}_HOST_PORT", default_port),
        dbname=settings.get(f"{prefix}_DB") or database,
        user=username,
        password=require(settings, password_field),
        connect_timeout=4,
        application_name=f"cinemabooking_{purpose}",
        options="-c statement_timeout=60000 -c lock_timeout=5000 -c timezone=UTC",
    )


def connect(settings, node, purpose="admin"):
    return psycopg.connect(**connection_options(settings, node, purpose))


def check_branch(conn, node):
    row = conn.execute("SELECT code FROM cinema.branch_node").fetchone()
    expected = BRANCHES[node][0]
    if row != (expected,):
        raise ValueError(f"PostgreSQL {node} must host branch {expected}. Check the endpoint and migration.")


def lock_operation(conn, operation):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s), 0)", (f"cinemabooking.{operation}",))


def provision_logins(conn, settings, node):
    for username, password_field, grants in LOGINS[node].values():
        if username == "cinema_api" and not settings.get(password_field):
            continue
        password = require(settings, password_field)
        role = conn.execute(
            """SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
               FROM pg_catalog.pg_roles WHERE rolname = %s""",
            (username,),
        ).fetchone()
        identifier = sql.Identifier(username)
        if role is None:
            conn.execute(sql.SQL("CREATE ROLE {} NOINHERIT").format(identifier))
        elif role[0]:
            raise ValueError(f"Role {username} already has administrative privileges.")

        encoding = conn.info.encoding
        verifier = conn.pgconn.encrypt_password(
            password.encode(encoding), username.encode(encoding), b"scram-sha-256"
        ).decode(encoding)
        conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(identifier, sql.Literal(verifier)))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA cinema TO {}").format(identifier))
        conn.execute(sql.SQL("GRANT SELECT ON cinema.branch_node TO {}").format(identifier))
        conn.execute(grants)


def migrate(settings, node):
    with connect(settings, node) as conn:
        lock_operation(conn, "migrate")
        conn.execute("CREATE SCHEMA IF NOT EXISTS cinema")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cinema.schema_migrations (
                version text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
            )
        """)
        applied = dict(conn.execute("SELECT version, checksum FROM cinema.schema_migrations").fetchall())
        executed = []
        for path in sorted((DATABASE_DIR / "migrations").glob("[0-9]*.sql")):
            contents = path.read_text(encoding="utf-8")
            checksum = sha256(contents.encode("utf-8")).hexdigest()
            if path.name in applied:
                if applied[path.name] != checksum:
                    raise ValueError(f"Applied migration was edited: {path.name}")
                continue
            conn.execute(contents)
            conn.execute(
                "INSERT INTO cinema.schema_migrations (version, checksum) VALUES (%s, %s)",
                (path.name, checksum),
            )
            executed.append(path.name)

        conn.execute(
            "INSERT INTO cinema.branch_node (code) VALUES (%s) ON CONFLICT (singleton) DO NOTHING",
            (BRANCHES[node][0],),
        )
        check_branch(conn, node)
        provision_logins(conn, settings, node)
    print(f"PostgreSQL {node} ({BRANCHES[node][0]}) applied {len(executed)} migrations.")


def sync_catalog(settings):
    with connect(settings, "b", "catalog") as target:
        lock_operation(target, "sync_catalog")
        check_branch(target, "b")
        with connect(settings, "a", "catalog") as source:
            source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            check_branch(source, "a")
            movies = source.execute(
                "SELECT id, title, synopsis, duration_minutes, is_active FROM cinema.movies ORDER BY id"
            ).fetchall()
            users = source.execute(
                "SELECT id, email, display_name, role, is_active FROM cinema.users ORDER BY id"
            ).fetchall()

        with target.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO cinema.movies AS target (id, title, synopsis, duration_minutes, is_active)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    title = EXCLUDED.title, synopsis = EXCLUDED.synopsis,
                    duration_minutes = EXCLUDED.duration_minutes, is_active = EXCLUDED.is_active
                WHERE (target.title, target.synopsis, target.duration_minutes, target.is_active)
                      IS DISTINCT FROM
                      (EXCLUDED.title, EXCLUDED.synopsis, EXCLUDED.duration_minutes, EXCLUDED.is_active)
            """, movies)
            movies_changed = cursor.rowcount
            # Free stale email assignments before upserting. A different user may have
            # taken over an address while B was offline.
            if users:
                cursor.execute("""
                    WITH desired AS (
                        SELECT * FROM unnest(%s::uuid[], %s::text[]) AS account (id, email)
                    )
                    UPDATE cinema.users AS current
                    SET email = gen_random_uuid()::text || '@catalog-sync.invalid'
                    FROM desired AS owner, desired AS next_owner
                    WHERE current.id = owner.id AND current.email = next_owner.email
                        AND current.id <> next_owner.id
                """, ([account[0] for account in users], [account[1] for account in users]))
            cursor.executemany("""
                INSERT INTO cinema.users AS target (id, email, display_name, role, is_active)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    email = EXCLUDED.email, display_name = EXCLUDED.display_name,
                    role = EXCLUDED.role, is_active = EXCLUDED.is_active
                WHERE (target.email, target.display_name, target.role, target.is_active)
                      IS DISTINCT FROM
                      (EXCLUDED.email, EXCLUDED.display_name, EXCLUDED.role, EXCLUDED.is_active)
            """, users)
            users_changed = cursor.rowcount
    print(f"Catalog A to B committed. Movie rows changed {movies_changed}, user rows changed {users_changed}.")


def seed(settings, extra_showtimes):
    with connect(settings, "a") as conn:
        check_branch(conn, "a")
        conn.execute((DATABASE_DIR / "seeds/catalog.sql").read_text(encoding="utf-8"))
    sync_catalog(settings)
    for node in BRANCHES:
        with connect(settings, node) as conn:
            check_branch(conn, node)
            lock_operation(conn, "seed_branch")
            conn.execute("SELECT set_config('cinema.seed_extra_showtimes', %s, true)", (str(extra_showtimes),))
            conn.execute((DATABASE_DIR / "seeds/branch.sql").read_text(encoding="utf-8"))
        print(f"Seed committed on PostgreSQL {node} ({BRANCHES[node][0]}).")


def seed_demo_auth(settings):
    from pwdlib import PasswordHash
    from pwdlib.exceptions import UnknownHashError

    passwords = {
        "CUSTOMER": require(settings, "DEMO_CUSTOMER_PASSWORD"),
        "ADMIN": require(settings, "DEMO_ADMIN_PASSWORD"),
    }
    legacy_accounts = {
        "buyer@example.test": "buyer",
        "admin@example.test": "admin",
    }
    branch_accounts = [
        f"{branch}.{name}@example.test"
        for branch in ("ct", "hcm")
        for name in ("admin", "user1", "user2", "user3", "user4")
    ]
    emails = [*legacy_accounts, *branch_accounts]
    keys = [*legacy_accounts.values(), *branch_accounts]
    hasher = PasswordHash.recommended()

    with connect(settings, "a") as conn:
        check_branch(conn, "a")
        accounts = conn.execute("""
            SELECT u.id, u.email, u.role, credentials.password_hash
            FROM unnest(%s::text[], %s::text[]) AS seed (email, key)
            JOIN cinema.users AS u ON u.email = seed.email
                AND u.id = md5('demo:user:' || seed.key)::uuid
            LEFT JOIN cinema.user_credentials AS credentials ON credentials.user_id = u.id
            ORDER BY u.email
        """, (emails, keys)).fetchall()
        missing = legacy_accounts.keys() - {email for _, email, _, _ in accounts}
        if missing:
            raise ValueError(f"Seed account {min(missing)} is missing. Run seed first.")

        changes = []
        for user_id, _, role, stored_hash in accounts:
            password = passwords[role]
            if stored_hash:
                try:
                    if hasher.verify(password, stored_hash):
                        continue
                except UnknownHashError:
                    pass
            changes.append((user_id, hasher.hash(password)))

        with conn.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO cinema.user_credentials (user_id, password_hash)
                VALUES (%s, %s)
                ON CONFLICT (user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash
            """, changes)
    print(f"Checked {len(accounts)} seeded credentials on PostgreSQL A; updated {len(changes)}.")


def configure_fdw(settings):
    # Seen from PostgreSQL A on M1, B is usually the same Tailscale address the scripts use.
    host = settings.get("POSTGRES_B_FDW_HOST") or require(settings, "POSTGRES_B_CLIENT_HOST")
    remote_port = port(settings, "POSTGRES_B_FDW_PORT", 5432)
    database = settings.get("POSTGRES_B_DB") or BRANCHES["b"][1]
    username, password_field, _ = LOGINS["b"]["fdw"]
    password = require(settings, password_field)
    with connect(settings, "a") as conn:
        check_branch(conn, "a")
        lock_operation(conn, "configure_fdw")
        conn.execute("CREATE EXTENSION IF NOT EXISTS postgres_fdw")
        conn.execute("CREATE SCHEMA IF NOT EXISTS cinema_remote")
        conn.execute(sql.SQL("""
            CREATE SERVER IF NOT EXISTS cinema_hcm FOREIGN DATA WRAPPER postgres_fdw
            OPTIONS (host {}, port {}, dbname {}, connect_timeout '4',
                     updatable 'false', truncatable 'false', options '-c statement_timeout=15000')
        """).format(sql.Literal(host), sql.Literal(str(remote_port)), sql.Literal(database)))
        conn.execute(sql.SQL("""
            ALTER SERVER cinema_hcm OPTIONS (SET host {}, SET port {}, SET dbname {})
        """).format(sql.Literal(host), sql.Literal(str(remote_port)), sql.Literal(database)))
        mapping = sql.SQL("user {}, password {}").format(sql.Literal(username), sql.Literal(password))
        conn.execute(sql.SQL("""
            CREATE USER MAPPING IF NOT EXISTS FOR cinema_report SERVER cinema_hcm OPTIONS ({})
        """).format(mapping))
        conn.execute(sql.SQL("""
            ALTER USER MAPPING FOR cinema_report SERVER cinema_hcm OPTIONS (SET user {}, SET password {})
        """).format(sql.Literal(username), sql.Literal(password)))
        conn.execute((DATABASE_DIR / "reports/fdw.sql").read_text(encoding="utf-8"))

        conn.execute("SET LOCAL ROLE cinema_report")
        if conn.execute("SELECT code FROM cinema_remote.branch_node").fetchone() != ("HCM",):
            raise ValueError("The FDW endpoint must point to the HCM branch.")
        conn.execute("SELECT * FROM cinema_remote.local_showtimes LIMIT 1").fetchone()
        conn.execute("SELECT * FROM cinema_remote.local_bookings LIMIT 1").fetchone()
    print("Read-only FDW from PostgreSQL A to B is ready.")


def report_query(scope, report_name, explain=False):
    if scope == "remote":
        showtimes = sql.Identifier("cinema_remote", "local_showtimes")
        bookings = sql.Identifier("cinema_remote", "local_bookings")
    else:
        showtimes = sql.Identifier("cinema", f"{scope}_showtimes")
        bookings = sql.Identifier("cinema", f"{scope}_bookings")
    query = sql.SQL(REPORTS[report_name]).format(showtimes=showtimes, bookings=bookings)
    if explain:
        query = sql.SQL("EXPLAIN (ANALYZE, VERBOSE) ") + query
    return query


def report(settings, args):
    parameters = (args.user_id,) if args.report == "history" else None
    with connect(settings, "a", "report") as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        check_branch(conn, "a")
        cursor = conn.execute(report_query(args.scope, args.report, args.explain), parameters)
        columns = [column.name for column in cursor.description]
        rows = cursor.fetchall()
    if not args.explain:
        print("\t".join(columns))
    for row in rows:
        print("\t".join("" if value is None else str(value) for value in row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    commands = parser.add_subparsers(dest="command", required=True)
    migrations = commands.add_parser("migrate")
    migrations.add_argument("--node", choices=("a", "b", "all"), default="all")
    seeding = commands.add_parser("seed")
    seeding.add_argument("--extra-showtimes", type=int, default=0, metavar="0..5000")
    commands.add_parser("sync-catalog")
    commands.add_parser("seed-demo-auth")
    commands.add_parser("configure-fdw")
    reporting = commands.add_parser("report")
    reporting.add_argument("scope", choices=("local", "remote", "global"))
    reporting.add_argument("report", choices=tuple(REPORTS))
    reporting.add_argument("--user-id", type=UUID)
    reporting.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    settings = load_settings(args.env_file)

    try:
        if args.command == "migrate":
            for node in BRANCHES if args.node == "all" else (args.node,):
                migrate(settings, node)
        elif args.command == "seed":
            if not 0 <= args.extra_showtimes <= 5000:
                parser.error("--extra-showtimes must be between 0 and 5000")
            seed(settings, args.extra_showtimes)
        elif args.command == "sync-catalog":
            sync_catalog(settings)
        elif args.command == "seed-demo-auth":
            seed_demo_auth(settings)
        elif args.command == "configure-fdw":
            configure_fdw(settings)
        else:
            if args.report == "history" and args.user_id is None:
                parser.error("report history requires --user-id")
            report(settings, args)
    except (psycopg.Error, ValueError) as error:
        message = str(error).splitlines()[0]
        for name, value in settings.items():
            if name.endswith(("_PASSWORD", "_SECRET")) and value:
                message = message.replace(value, "[redacted]")
        parser.exit(1, f"{type(error).__name__}: {message}\n")


if __name__ == "__main__":
    main()

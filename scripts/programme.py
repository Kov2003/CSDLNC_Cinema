"""Seed a dated programme for both CinemaBooking branches."""

import argparse
from datetime import date
from pathlib import Path

import psycopg

from scripts import db


def seed_programme(settings, start_date=None, end_date=None):
    catalogue_sql = (db.DATABASE_DIR / "seeds/programme_catalog.sql").read_text(encoding="utf-8")
    branch_sql = (db.DATABASE_DIR / "seeds/programme_branch.sql").read_text(encoding="utf-8")

    with db.connect(settings, "a") as conn:
        db.check_branch(conn, "a")
        db.lock_operation(conn, "programme_catalog")
        if start_date is None:
            start_date = conn.execute("""
                SELECT (clock_timestamp() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
            """).fetchone()[0]
        end_date = end_date or date(start_date.year, 12, 31)
        if end_date < start_date:
            raise ValueError("--end must be on or after --start.")
        movie_ids = conn.execute(catalogue_sql).fetchone()[0]

    db.sync_catalog(settings)
    for node, (branch, _, _) in db.BRANCHES.items():
        with db.connect(settings, node) as conn:
            db.check_branch(conn, node)
            db.lock_operation(conn, "seed_branch")
            conn.execute("""
                SELECT set_config('cinema.programme_start', %s, true),
                       set_config('cinema.programme_end', %s, true),
                       set_config('cinema.programme_movie_ids', %s, true)
            """, (start_date.isoformat(), end_date.isoformat(), movie_ids))
            conn.execute(branch_sql)
        print(f"Programme committed for {branch}: {start_date} to {end_date}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=db.ROOT / ".env")
    parser.add_argument("--start", type=date.fromisoformat, help="First date, default today in Vietnam.")
    parser.add_argument("--end", type=date.fromisoformat, help="Last date, default December 31 of the start year.")
    args = parser.parse_args()
    try:
        seed_programme(db.load_settings(args.env_file), args.start, args.end)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except psycopg.Error as error:
        parser.exit(1, f"Programme seed failed ({error.sqlstate or type(error).__name__}).\n")


if __name__ == "__main__":
    main()

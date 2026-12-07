from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from redis.exceptions import RedisError

from scripts import db

from .models import ApiError, Branch, Movie, SeatMap
from .redis_store import RedisStore, hold_keys
from .storage import Database, active_account, showtime_row


MOVIES = TypeAdapter(list[Movie])


class Catalog:
    def __init__(self, database: Database, redis: RedisStore, cache_ttl_seconds: int):
        self.database = database
        self.redis = redis
        self.cache_ttl_seconds = cache_ttl_seconds

    def movies(self, branch: Branch):
        cache_status = "MISS"
        with self.database.transaction(branch, snapshot=True) as conn:
            revision = conn.execute("SELECT version FROM cinema.movie_cache_version").fetchone()["version"]
            key = f"cache:movies:{branch}:{revision}"
            try:
                cached = self.redis.primary.get(key)
                if cached is not None:
                    return MOVIES.validate_json(cached), "HIT"
            except RedisError:
                cache_status = "BYPASS"
            except ValidationError:
                pass

            movies = MOVIES.validate_python(conn.execute("""
                SELECT id, title, synopsis, duration_minutes FROM cinema.movies
                WHERE is_active ORDER BY title, id
            """).fetchall())

        if cache_status == "MISS":
            try:
                self.redis.primary.set(key, MOVIES.dump_json(movies), ex=self.cache_ttl_seconds)
            except RedisError:
                cache_status = "BYPASS"
        return movies, cache_status

    def cinemas(self, branch: Branch):
        with self.database.transaction(branch) as conn:
            return conn.execute("""
                SELECT id, branch_code AS branch, name, address FROM cinema.cinemas ORDER BY name, id
            """).fetchall()

    def showtimes(self, branch: Branch, movie_id: UUID | None, cinema_id: UUID | None, upcoming: bool):
        parameters = {"movie": movie_id, "cinema": cinema_id, "upcoming": upcoming}
        with self.database.transaction(branch) as conn:
            return conn.execute("""
                SELECT sh.showtime_id, sh.branch_code AS branch, sh.cinema_id, sh.cinema_name,
                       sh.room_id, sh.room_name, sh.movie_id, sh.movie_title, sh.starts_at, sh.ends_at
                FROM cinema.local_showtimes AS sh
                JOIN cinema.movies AS m ON m.id = sh.movie_id AND m.is_active
                WHERE (%(movie)s::uuid IS NULL OR sh.movie_id = %(movie)s)
                  AND (%(cinema)s::uuid IS NULL OR sh.cinema_id = %(cinema)s)
                  AND (NOT %(upcoming)s OR sh.starts_at > statement_timestamp())
                ORDER BY sh.starts_at, sh.showtime_id
            """, parameters).fetchall()

    def seats(self, branch: Branch, showtime_id: UUID) -> SeatMap:
        with self.database.transaction(branch) as conn:
            showtime_row(conn, showtime_id)
            rows = conn.execute("""
                SELECT state.seat_id, s.row_label, s.seat_number, state.price_vnd,
                       state.status, state.hold_expires_at,
                       sh.canceled_at IS NULL AND sh.starts_at > statement_timestamp() AS showtime_open
                FROM cinema.effective_showtime_seats AS state
                JOIN cinema.seats AS s ON s.id = state.seat_id
                JOIN cinema.showtimes AS sh ON sh.id = state.showtime_id
                WHERE state.showtime_id = %s
                ORDER BY s.row_label, s.seat_number
            """, (showtime_id,)).fetchall()

        keys = hold_keys(showtime_id, [row["seat_id"] for row in rows])
        redis_available = True
        try:
            if keys:
                reserved = self.redis.primary.mget(keys)
            else:
                self.redis.primary.ping()
                reserved = []
        except RedisError:
            redis_available = False
            reserved = [None] * len(rows)

        for row, token in zip(rows, reserved, strict=True):
            row["can_hold"] = (
                row.pop("showtime_open") and row["status"] == "AVAILABLE"
                and redis_available and token is None
            )
        return SeatMap(branch=branch, showtime_id=showtime_id, redis_available=redis_available, seats=rows)

    def history(self, user_id: UUID, branch: Branch | None):
        if branch is None:
            with self.database.transaction("CT") as conn:
                active_account(conn, user_id)
            with self.database.transaction("CT", purpose="report") as conn:
                rows = conn.execute(db.report_query("global", "history"), (user_id,)).fetchall()
        else:
            with self.database.transaction(branch) as conn:
                active_account(conn, user_id)
                rows = conn.execute(db.report_query("local", "history"), (user_id,)).fetchall()
        return [{**row, "branch": row["branch_code"]} for row in rows]

    def revenue(self, user_id: UUID, branch: Branch | None):
        with self.database.transaction(branch or "CT") as conn:
            if active_account(conn, user_id)["role"] != "ADMIN":
                raise ApiError(403, "ADMIN_REQUIRED", "Báo cáo doanh thu dành cho tài khoản quản trị.")
            if branch is not None:
                return conn.execute(db.report_query("local", "revenue")).fetchall()
        with self.database.transaction("CT", purpose="report") as reporter:
            return reporter.execute(db.report_query("global", "revenue")).fetchall()

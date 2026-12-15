from datetime import timedelta
from uuid import UUID

import psycopg
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from scripts import db

from .admin_catalog import MOVIE_SCHEDULE_LOCK
from .models import ApiError, Branch
from .storage import Database


class ShowtimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: UUID
    movie_id: UUID
    starts_at: AwareDatetime
    price_vnd: int = Field(gt=0, le=999_999_999_999, strict=True)


class AdminShowtimes:
    def __init__(self, database: Database):
        self.database = database

    def rooms(self, branch: Branch):
        with self.database.transaction(branch) as conn:
            return conn.execute("""
                SELECT r.id, c.id AS cinema_id, c.name AS cinema_name, r.name, count(s.id) AS seat_count
                FROM cinema.rooms AS r
                JOIN cinema.cinemas AS c ON c.id = r.cinema_id
                LEFT JOIN cinema.seats AS s ON s.room_id = r.id
                GROUP BY r.id, c.id
                ORDER BY c.name, r.name, r.id
            """).fetchall()

    def showtimes(self, branch: Branch):
        with self.database.transaction(branch) as conn:
            return read_showtimes(conn)

    def create(self, branch: Branch, data: ShowtimeInput):
        return self._save(branch, data)

    def update(self, branch: Branch, showtime_id: UUID, data: ShowtimeInput):
        return self._save(branch, data, showtime_id)

    def _save(self, branch: Branch, data: ShowtimeInput, showtime_id: UUID | None = None):
        with self.database.transaction("CT") as catalogue:
            # Serialize with hiding a movie before any change to a branch's showtimes.
            db.lock_operation(catalogue, MOVIE_SCHEDULE_LOCK)
            movie = movie_schedule_info(catalogue, data.movie_id)
            if movie is None or not movie["is_active"]:
                raise ApiError(409, "MOVIE_INACTIVE", "Hãy chọn phim đang hiển thị.")

            with self.database.transaction(branch) as conn:
                db.lock_operation(conn, "seed_branch")
                current = lock_showtime(conn, showtime_id) if showtime_id is not None else None
                if current is not None:
                    ensure_mutable(conn, current)
                if branch == "HCM" and movie_schedule_info(conn, data.movie_id) != movie:
                    raise ApiError(409, "MOVIE_NOT_SYNCED", "Hãy đồng bộ phim sang TP. Hồ Chí Minh trước khi xếp lịch.")

                starts_at = data.starts_at
                duration = timedelta(minutes=movie["duration_minutes"])
                if current is not None and current["movie_id"] == data.movie_id:
                    duration = current["ends_at"] - current["starts_at"]
                try:
                    ends_at = starts_at + duration
                except OverflowError as error:
                    raise ApiError(422, "INVALID_INPUT", "Giờ kết thúc nằm ngoài khoảng ngày hợp lệ.") from error
                validate_slot(conn, data.room_id, starts_at, ends_at, showtime_id)
                values = (data.room_id, data.movie_id, starts_at, ends_at)
                try:
                    if current is None:
                        showtime_id = conn.execute("""
                            INSERT INTO cinema.showtimes (room_id, movie_id, starts_at, ends_at)
                            VALUES (%s, %s, %s, %s) RETURNING id
                        """, values).fetchone()["id"]
                        add_seats(conn, showtime_id, data)
                    else:
                        update_showtime(conn, showtime_id, data, values, current["room_id"])
                except psycopg.errors.ExclusionViolation as error:
                    raise overlap() from error
                return read_showtimes(conn, showtime_id)[0]

    def cancel(self, branch: Branch, showtime_id: UUID):
        with self.database.transaction(branch) as conn:
            showtime = lock_showtime(conn, showtime_id)
            if showtime["canceled_at"] is None:
                now = ensure_mutable(conn, showtime)
                conn.execute("UPDATE cinema.showtimes SET canceled_at = %s WHERE id = %s", (now, showtime_id))
            return read_showtimes(conn, showtime_id)[0]


def movie_schedule_info(conn, movie_id):
    return conn.execute(
        "SELECT duration_minutes, is_active FROM cinema.movies WHERE id = %s", (movie_id,)
    ).fetchone()


def read_showtimes(conn, showtime_id=None):
    return conn.execute("""
        SELECT sh.id AS showtime_id, c.branch_code AS branch, c.id AS cinema_id, c.name AS cinema_name,
               r.id AS room_id, r.name AS room_name, m.id AS movie_id, m.title AS movie_title,
               sh.starts_at, sh.ends_at, sh.canceled_at, inventory.price_vnd, inventory.seat_count,
               inventory.held_count, inventory.booked_count,
               sh.canceled_at IS NULL AND sh.starts_at > statement_timestamp()
                   AND inventory.held_count = 0 AND inventory.booked_count = 0
                   AND NOT EXISTS (SELECT FROM cinema.bookings AS b WHERE b.showtime_id = sh.id) AS editable
        FROM cinema.showtimes AS sh
        JOIN cinema.rooms AS r ON r.id = sh.room_id
        JOIN cinema.cinemas AS c ON c.id = r.cinema_id
        JOIN cinema.movies AS m ON m.id = sh.movie_id
        CROSS JOIN LATERAL (
            SELECT count(*) AS seat_count, min(price_vnd)::bigint AS price_vnd,
                   count(*) FILTER (
                       WHERE status = 'HELD' AND hold_expires_at > statement_timestamp()
                   ) AS held_count,
                   count(*) FILTER (WHERE status = 'BOOKED') AS booked_count
            FROM cinema.showtime_seats AS ss WHERE ss.showtime_id = sh.id
        ) AS inventory
        WHERE %s::uuid IS NULL OR sh.id = %s
        ORDER BY sh.starts_at DESC, sh.id
    """, (showtime_id, showtime_id)).fetchall()


def lock_showtime(conn, showtime_id):
    row = conn.execute("""
        SELECT id, room_id, movie_id, starts_at, ends_at, canceled_at
        FROM cinema.showtimes WHERE id = %s FOR UPDATE
    """, (showtime_id,)).fetchone()
    if row is None:
        raise ApiError(404, "SHOWTIME_NOT_FOUND", "Suất chiếu không có ở chi nhánh này.")
    return row


def ensure_mutable(conn, showtime):
    if showtime["canceled_at"] is not None:
        raise ApiError(409, "SHOWTIME_CANCELED", "Suất chiếu đã hủy.")
    status = conn.execute("""
        SELECT clock_timestamp() AS now,
            EXISTS (
                SELECT FROM cinema.showtime_seats
                WHERE showtime_id = %(id)s AND status = 'HELD' AND hold_expires_at > clock_timestamp()
            ) AS has_holds,
            EXISTS (SELECT FROM cinema.bookings WHERE showtime_id = %(id)s) OR EXISTS (
                SELECT FROM cinema.showtime_seats WHERE showtime_id = %(id)s AND status = 'BOOKED'
            ) AS has_bookings
    """, {"id": showtime["id"]}).fetchone()
    if showtime["starts_at"] <= status["now"]:
        raise ApiError(409, "SHOWTIME_STARTED", "Suất chiếu đã bắt đầu.")
    if status["has_bookings"] or status["has_holds"]:
        raise ApiError(409, "SHOWTIME_IN_USE", "Suất chiếu đã có vé bán hoặc lượt giữ ghế còn hiệu lực.")
    return status["now"]


def validate_slot(conn, room_id, starts_at, ends_at, showtime_id):
    if starts_at <= conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]:
        raise ApiError(409, "SHOWTIME_STARTED", "Giờ bắt đầu phải nằm trong tương lai.")
    if not conn.execute("SELECT id FROM cinema.rooms WHERE id = %s", (room_id,)).fetchone():
        raise ApiError(404, "ROOM_NOT_FOUND", "Phòng chiếu không có ở chi nhánh này.")
    if conn.execute("""
        SELECT FROM cinema.showtimes
        WHERE room_id = %s AND canceled_at IS NULL AND starts_at < %s AND ends_at > %s
            AND (%s::uuid IS NULL OR id <> %s)
    """, (room_id, ends_at, starts_at, showtime_id, showtime_id)).fetchone() is not None:
        raise overlap()


def overlap():
    return ApiError(409, "SHOWTIME_OVERLAP", "Phòng đã có suất chiếu trong khung giờ này.")


def add_seats(conn, showtime_id, data):
    inserted = conn.execute("""
        INSERT INTO cinema.showtime_seats (showtime_id, seat_id, room_id, price_vnd)
        SELECT %s, id, room_id, %s FROM cinema.seats WHERE room_id = %s
    """, (showtime_id, data.price_vnd, data.room_id))
    if not inserted.rowcount:
        raise ApiError(409, "ROOM_WITHOUT_SEATS", "Phòng này chưa có sơ đồ ghế.")


def update_showtime(conn, showtime_id, data, values, old_room_id):
    if old_room_id != data.room_id:
        conn.execute("""
            DELETE FROM cinema.showtime_seats WHERE showtime_id = %s
                AND (status = 'AVAILABLE' OR (status = 'HELD' AND hold_expires_at <= clock_timestamp()))
        """, (showtime_id,))
    conn.execute("""
        UPDATE cinema.showtimes SET room_id = %s, movie_id = %s, starts_at = %s, ends_at = %s
        WHERE id = %s
    """, (*values, showtime_id))
    if old_room_id != data.room_id:
        add_seats(conn, showtime_id, data)
    else:
        conn.execute(
            "UPDATE cinema.showtime_seats SET price_vnd = %s WHERE showtime_id = %s", (data.price_vnd, showtime_id)
        )

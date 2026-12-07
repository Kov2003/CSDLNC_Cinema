from datetime import timedelta
from uuid import UUID, uuid4

import psycopg
from redis.exceptions import RedisError

from .models import ApiError, BookingResponse, Branch, CancelResponse, HoldRequest, HoldResponse
from .redis_store import RedisStore
from .storage import Database, active_account, showtime_row


def db_now(conn):
    return conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]


def seat_rows(conn, showtime_id, seat_ids, *, lock=False):
    query = """
        SELECT seat_id, price_vnd, status, hold_token, hold_expires_at, hold_user_id
        FROM cinema.showtime_seats
        WHERE showtime_id = %s AND seat_id = ANY(%s::uuid[])
        ORDER BY seat_id
    """
    return conn.execute(query + (" FOR UPDATE" if lock else ""), (showtime_id, seat_ids)).fetchall()


def require_available(rows, seat_ids, now):
    if len(rows) != len(seat_ids):
        raise ApiError(404, "SEAT_NOT_FOUND", "Có ghế không thuộc suất chiếu này.")
    if any(
        row["status"] == "BOOKED"
        or (row["status"] == "HELD" and row["hold_expires_at"] > now)
        for row in rows
    ):
        raise ApiError(409, "SEAT_UNAVAILABLE", "Có ghế đang được giữ hoặc đã bán.")


def lock_hold(conn, user_id, token):
    hold = conn.execute("""
        SELECT token, showtime_id, user_id, seat_ids, expires_at, canceled_at
        FROM cinema.holds WHERE token = %s AND user_id = %s FOR UPDATE
    """, (token, user_id)).fetchone()
    if hold is None:
        raise ApiError(404, "HOLD_NOT_FOUND", "Không tìm thấy lượt giữ ghế.")
    return hold


def require_unsold_hold(conn, hold):
    if conn.execute(
        "SELECT 1 FROM cinema.bookings WHERE hold_token = %s", (hold["token"],)
    ).fetchone():
        raise ApiError(409, "HOLD_BOOKED", "Lượt giữ đã được xác nhận.")


def lock_active_hold_seats(conn, hold):
    rows = seat_rows(conn, hold["showtime_id"], hold["seat_ids"], lock=True)
    now = db_now(conn)
    if hold["expires_at"] <= now:
        raise ApiError(409, "HOLD_EXPIRED", "Lượt giữ đã hết hạn.")
    if len(rows) != len(hold["seat_ids"]) or any(
        row["status"] != "HELD"
        or row["hold_token"] != hold["token"]
        or row["hold_user_id"] != hold["user_id"]
        or row["hold_expires_at"] != hold["expires_at"]
        for row in rows
    ):
        raise ApiError(409, "HOLD_CHANGED", "Trạng thái ghế đã thay đổi.")
    return rows, now


def clear_hold_fields(conn, hold, status, now):
    updated = conn.execute("""
        UPDATE cinema.showtime_seats
        SET status = %s, hold_token = NULL, hold_expires_at = NULL, hold_user_id = NULL
        WHERE showtime_id = %s AND seat_id = ANY(%s::uuid[]) AND status = 'HELD'
          AND hold_token = %s AND hold_user_id = %s AND hold_expires_at > %s
    """, (status, hold["showtime_id"], hold["seat_ids"], hold["token"], hold["user_id"], now))
    if updated.rowcount != len(hold["seat_ids"]):
        raise ApiError(409, "HOLD_CHANGED", "Trạng thái ghế đã thay đổi.")


def committed_booking(conn, user_id, token, key):
    result = conn.execute("""
        SELECT b.id AS booking_id, b.hold_token AS hold_id, b.showtime_id, b.total_vnd, b.confirmed_at,
               ARRAY(SELECT d.seat_id FROM cinema.booking_details AS d
                     WHERE d.booking_id = b.id ORDER BY d.seat_id) AS seat_ids
        FROM cinema.bookings AS b
        JOIN cinema.payments AS p ON p.booking_id = b.id
        WHERE b.user_id = %s AND b.idempotency_key = %s
    """, (user_id, key)).fetchone()
    if result is not None and result["hold_id"] != token:
        raise ApiError(409, "IDEMPOTENCY_KEY_REUSED", "Khóa idempotency đã được dùng cho lượt giữ khác.")
    return result


def write_booking(conn, hold, rows, now, key):
    total = sum(row["price_vnd"] for row in rows)
    receipt = conn.execute("""
        INSERT INTO cinema.bookings (showtime_id, user_id, hold_token, idempotency_key,
                                     confirmed_at, total_vnd)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id AS booking_id, hold_token AS hold_id, showtime_id, confirmed_at, total_vnd
    """, (hold["showtime_id"], hold["user_id"], hold["token"], key, now, total)).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO cinema.booking_details (booking_id, showtime_id, seat_id, price_vnd)
            VALUES (%s, %s, %s, %s)
        """, [
            (receipt["booking_id"], hold["showtime_id"], row["seat_id"], row["price_vnd"])
            for row in rows
        ])
    conn.execute("""
        INSERT INTO cinema.payments (booking_id, amount_vnd, paid_at) VALUES (%s, %s, %s)
    """, (receipt["booking_id"], total, now))
    clear_hold_fields(conn, hold, "BOOKED", now)
    return {**receipt, "seat_ids": hold["seat_ids"]}


class Bookings:
    def __init__(self, database: Database, redis: RedisStore, ttl_seconds: int):
        self.database = database
        self.redis = redis
        self.ttl_seconds = ttl_seconds

    def place_hold(self, user_id: UUID, request: HoldRequest) -> HoldResponse:
        with self.database.transaction(request.branch) as conn:
            active_account(conn, user_id)
            showtime = showtime_row(conn, request.showtime_id)
            rows = seat_rows(conn, request.showtime_id, request.seat_ids)
            now = db_now(conn)
            if showtime["starts_at"] <= now:
                raise ApiError(409, "SHOWTIME_STARTED", "Suất chiếu đã bắt đầu.")
            require_available(rows, request.seat_ids, now)
            expires_at = min(showtime["starts_at"], now + timedelta(seconds=self.ttl_seconds))

        token = uuid4()
        try:
            claimed = self.redis.claim(request.showtime_id, request.seat_ids, token, self.ttl_seconds)
        except RedisError as error:
            raise ApiError(503, "REDIS_UNAVAILABLE", "Redis Primary chưa sẵn sàng để giữ ghế.") from error
        if not claimed:
            raise ApiError(409, "SEAT_UNAVAILABLE", "Có ghế đang được giữ hoặc đã bán.")

        try:
            result = self._persist_hold(user_id, request, token, expires_at)
        except psycopg.OperationalError as error:
            # An unacknowledged commit can leave a valid hold. Keep its keys until TTL.
            try:
                with self.database.transaction(request.branch) as conn:
                    result = conn.execute("""
                        SELECT token AS hold_id, showtime_id, seat_ids, expires_at
                        FROM cinema.holds
                        WHERE token = %s AND user_id = %s AND canceled_at IS NULL
                          AND expires_at > clock_timestamp()
                    """, (token, user_id)).fetchone()
            except (psycopg.Error, ApiError):
                result = None
            if result is None:
                raise ApiError(503, "HOLD_RESULT_UNKNOWN", "Chưa xác minh được kết quả giữ ghế.") from error
        except (ApiError, psycopg.Error):
            self.redis.release(request.showtime_id, request.seat_ids, token)
            raise
        return HoldResponse(branch=request.branch, **result)

    def _persist_hold(self, user_id, request, token, expires_at):
        with self.database.transaction(request.branch) as conn:
            active_account(conn, user_id)
            showtime = showtime_row(conn, request.showtime_id, lock=True)
            rows = seat_rows(conn, request.showtime_id, request.seat_ids, lock=True)
            now = db_now(conn)
            expires_at = min(expires_at, showtime["starts_at"])
            if expires_at <= now:
                raise ApiError(409, "HOLD_EXPIRED", "Thời gian giữ ghế đã hết.")
            require_available(rows, request.seat_ids, now)
            result = conn.execute("""
                INSERT INTO cinema.holds (token, showtime_id, user_id, seat_ids, created_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING token AS hold_id, showtime_id, seat_ids, expires_at
            """, (token, request.showtime_id, user_id, request.seat_ids, now, expires_at)).fetchone()
            conn.execute("""
                UPDATE cinema.showtime_seats
                SET status = 'HELD', hold_token = %s, hold_user_id = %s, hold_expires_at = %s
                WHERE showtime_id = %s AND seat_id = ANY(%s::uuid[])
            """, (token, user_id, expires_at, request.showtime_id, request.seat_ids))
        return result

    def cancel(self, branch: Branch, user_id: UUID, token: UUID) -> CancelResponse:
        with self.database.transaction(branch) as conn:
            active_account(conn, user_id)
            hold = lock_hold(conn, user_id, token)
            if hold["canceled_at"] is None:
                require_unsold_hold(conn, hold)
                _, now = lock_active_hold_seats(conn, hold)
                clear_hold_fields(conn, hold, "AVAILABLE", now)
                conn.execute("UPDATE cinema.holds SET canceled_at = %s WHERE token = %s", (now, token))

        cleaned = self.redis.release(hold["showtime_id"], hold["seat_ids"], token)
        return CancelResponse(hold_id=token, redis_cleanup_pending=not cleaned)

    def confirm(self, branch: Branch, user_id: UUID, token: UUID, key: UUID) -> BookingResponse:
        try:
            result = self._confirm_transaction(branch, user_id, token, key)
        except (psycopg.OperationalError, psycopg.errors.UniqueViolation) as error:
            unknown = ApiError(
                503, "CONFIRM_RESULT_UNKNOWN", "Chưa xác minh được thanh toán. Hãy thử lại với cùng khóa idempotency."
            )
            try:
                with self.database.transaction(branch) as conn:
                    result = committed_booking(conn, user_id, token, key)
            except (psycopg.Error, ApiError) as recovery_error:
                if isinstance(recovery_error, ApiError) and recovery_error.status == 409:
                    raise
                raise unknown from recovery_error
            if result is None:
                if isinstance(error, psycopg.errors.UniqueViolation):
                    raise ApiError(409, "BOOKING_CONFLICT", "Ghế hoặc lượt giữ đã được xác nhận.") from error
                raise unknown from error
        cleaned = self.redis.release(result["showtime_id"], result["seat_ids"], token)
        return BookingResponse(branch=branch, redis_cleanup_pending=not cleaned, **result)

    def _confirm_transaction(self, branch, user_id, token, key):
        with self.database.transaction(branch) as conn:
            active_account(conn, user_id)
            result = committed_booking(conn, user_id, token, key)
            if result is not None:
                return result

            hold = lock_hold(conn, user_id, token)
            result = committed_booking(conn, user_id, token, key)
            if result is not None:
                return result
            if hold["canceled_at"] is not None:
                raise ApiError(409, "HOLD_CANCELED", "Lượt giữ đã được hủy.")
            require_unsold_hold(conn, hold)
            showtime = showtime_row(conn, hold["showtime_id"], lock=True)
            rows, now = lock_active_hold_seats(conn, hold)
            if showtime["starts_at"] <= now:
                raise ApiError(409, "SHOWTIME_STARTED", "Suất chiếu đã bắt đầu.")
            return write_booking(conn, hold, rows, now, key)

from contextlib import contextmanager
from uuid import UUID

import psycopg
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import ConnectionPool

from scripts import db

from .models import ApiError, Branch


BRANCH_NODES = {code: node for node, (code, _, _) in db.BRANCHES.items()}
POOL_PURPOSES = (("a", "api"), ("b", "api"), ("a", "report"))


def pool_size(settings):
    value = settings.get("DB_POOL_MAX_SIZE") or "10"
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 100:
        raise ValueError("DB_POOL_MAX_SIZE must be an integer from 1 to 100.")
    return int(value)


class Database:
    def __init__(self, settings):
        self.settings = settings
        max_size = pool_size(settings)
        # Open in the background so the API starts while a branch node is still down.
        self.pools = {
            (node, purpose): ConnectionPool(
                kwargs=db.connection_options(settings, node, purpose),
                min_size=1, max_size=max_size, timeout=4, reconnect_timeout=10,
                check=ConnectionPool.check_connection, name=f"{node}-{purpose}", open=False,
            )
            for node, purpose in POOL_PURPOSES
        }
        for pool in self.pools.values():
            pool.open(wait=False)

    def close(self):
        for pool in self.pools.values():
            pool.close()

    @contextmanager
    def transaction(self, branch: Branch, *, purpose="api", snapshot=False):
        node = BRANCH_NODES[branch]
        with self.pools[node, purpose].connection() as conn:
            # Pooled connections keep the row factory of their previous transaction.
            conn.row_factory = tuple_row
            if snapshot:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            try:
                db.check_branch(conn, node)
            except ValueError as error:
                raise ApiError(503, "BRANCH_MISMATCH", "Cấu hình kết nối sai node PostgreSQL.") from error
            conn.row_factory = dict_row
            yield conn

    def health(self, branch: Branch) -> dict:
        try:
            with self.transaction(branch):
                return {"status": "up", "branch": branch}
        except (psycopg.Error, ApiError):
            return {"status": "down", "branch": branch}


def active_account(conn, user_id: UUID) -> dict:
    user = conn.execute("""
        SELECT id, email, display_name, role FROM cinema.users WHERE id = %s AND is_active
    """, (user_id,)).fetchone()
    if user is None:
        raise ApiError(403, "ACCOUNT_UNAVAILABLE", "Tài khoản chưa hoạt động trên chi nhánh này.")
    return user


def showtime_row(conn, showtime_id: UUID, *, lock=False) -> dict:
    query = "SELECT starts_at, canceled_at FROM cinema.showtimes WHERE id = %s"
    row = conn.execute(query + (" FOR SHARE" if lock else ""), (showtime_id,)).fetchone()
    if row is None:
        raise ApiError(404, "SHOWTIME_NOT_FOUND", "Suất chiếu không có ở chi nhánh này.")
    if row["canceled_at"] is not None:
        raise ApiError(409, "SHOWTIME_CANCELED", "Suất chiếu đã hủy.")
    return row

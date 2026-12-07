from contextlib import contextmanager
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from scripts import db

from .models import ApiError, Branch


BRANCH_NODES = {code: node for node, (code, _, _) in db.BRANCHES.items()}


class Database:
    def __init__(self, settings):
        self.settings = settings
        for node in BRANCH_NODES.values():
            db.require(settings, f"POSTGRES_{node.upper()}_API_PASSWORD")
        db.require(settings, "POSTGRES_A_REPORT_PASSWORD")

    @contextmanager
    def transaction(self, branch: Branch, *, purpose="api", snapshot=False):
        node = BRANCH_NODES[branch]
        with db.connect(self.settings, node, purpose) as conn:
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

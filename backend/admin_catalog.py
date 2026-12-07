import logging
import re
from typing import Annotated

import psycopg
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from scripts import db

from .auth import Auth
from .models import ApiError
from .storage import Database, active_account


LOGGER = logging.getLogger(__name__)
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@.\s]+(?:\.[^@.\s]+)+")
MOVIE_COLUMNS = "id, title, synopsis, duration_minutes, is_active"
ACCOUNT_COLUMNS = "id, email, display_name, role, is_active"
MOVIE_SCHEDULE_LOCK = "admin_movie_schedule"
Password = Annotated[SecretStr, Field(min_length=1, max_length=256)]


class MovieInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    synopsis: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    duration_minutes: int = Field(ge=1, le=32767)


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)]
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.lower()
        if not EMAIL_PATTERN.fullmatch(email):
            raise ValueError("Email không hợp lệ.")
        return email


class AccountCreate(AccountInput):
    password: Password


class PasswordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Password


def movie_not_found():
    return ApiError(404, "MOVIE_NOT_FOUND", "Không tìm thấy phim.")


def account_not_found():
    return ApiError(404, "ACCOUNT_NOT_FOUND", "Không tìm thấy tài khoản.")


def duplicate_email():
    return ApiError(409, "EMAIL_ALREADY_USED", "Email này đã được sử dụng.")


def has_upcoming_showtimes(conn, movie_id):
    return conn.execute("""
        SELECT EXISTS (
            SELECT 1 FROM cinema.showtimes
            WHERE movie_id = %s AND canceled_at IS NULL AND starts_at > clock_timestamp()
        ) AS present
    """, (movie_id,)).fetchone()["present"]


class AdminCatalog:
    def __init__(self, database: Database, auth: Auth):
        self.database = database
        self.auth = auth

    def movies(self):
        with self.database.transaction("CT") as conn:
            return conn.execute(f"SELECT {MOVIE_COLUMNS} FROM cinema.movies ORDER BY title, id").fetchall()

    def create_movie(self, data: MovieInput):
        with self.database.transaction("CT") as conn:
            db.lock_operation(conn, MOVIE_SCHEDULE_LOCK)
            row = conn.execute(f"""
                INSERT INTO cinema.movies (title, synopsis, duration_minutes)
                VALUES (%s, %s, %s) RETURNING {MOVIE_COLUMNS}
            """, (data.title, data.synopsis, data.duration_minutes)).fetchone()
        return {"item": row, **self.sync()}

    def update_movie(self, movie_id, data: MovieInput):
        with self.database.transaction("CT") as conn:
            db.lock_operation(conn, MOVIE_SCHEDULE_LOCK)
            row = conn.execute(f"""
                UPDATE cinema.movies SET title = %s, synopsis = %s, duration_minutes = %s
                WHERE id = %s RETURNING {MOVIE_COLUMNS}
            """, (data.title, data.synopsis, data.duration_minutes, movie_id)).fetchone()
            if row is None:
                raise movie_not_found()
        return {"item": row, **self.sync()}

    def set_movie_active(self, movie_id, is_active: bool):
        with self.database.transaction("CT") as conn:
            db.lock_operation(conn, MOVIE_SCHEDULE_LOCK)
            row = conn.execute(
                f"SELECT {MOVIE_COLUMNS} FROM cinema.movies WHERE id = %s", (movie_id,)
            ).fetchone()
            if row is None:
                raise movie_not_found()
            if row["is_active"] != is_active:
                if not is_active:
                    self._check_movie_schedule(conn, movie_id)
                row = conn.execute(f"""
                    UPDATE cinema.movies SET is_active = %s WHERE id = %s RETURNING {MOVIE_COLUMNS}
                """, (is_active, movie_id)).fetchone()
        return {"item": row, **self.sync()}

    def _check_movie_schedule(self, source, movie_id):
        if not has_upcoming_showtimes(source, movie_id):
            with self.database.transaction("HCM") as branch:
                if not has_upcoming_showtimes(branch, movie_id):
                    return
        raise ApiError(409, "MOVIE_HAS_UPCOMING_SHOWTIMES", "Hãy xử lý các suất sắp chiếu trước khi ẩn phim.")

    def accounts(self):
        with self.database.transaction("CT") as conn:
            return conn.execute(f"SELECT {ACCOUNT_COLUMNS} FROM cinema.users ORDER BY email").fetchall()

    def create_account(self, data: AccountCreate):
        password_hash = self.auth.hasher.hash(data.password.get_secret_value())
        with self.database.transaction("CT") as conn:
            row = conn.execute(f"""
                INSERT INTO cinema.users (email, display_name)
                VALUES (%s, %s) ON CONFLICT (email) DO NOTHING RETURNING {ACCOUNT_COLUMNS}
            """, (data.email, data.display_name)).fetchone()
            if row is None:
                raise duplicate_email()
            conn.execute("""
                INSERT INTO cinema.user_credentials (user_id, password_hash) VALUES (%s, %s)
            """, (row["id"], password_hash))
        return {"item": row, **self.sync()}

    def update_account(self, account_id, data: AccountInput):
        try:
            with self.database.transaction("CT") as conn:
                row = conn.execute(f"""
                    UPDATE cinema.users SET email = %s, display_name = %s
                    WHERE id = %s RETURNING {ACCOUNT_COLUMNS}
                """, (data.email, data.display_name, account_id)).fetchone()
                if row is None:
                    raise account_not_found()
        except psycopg.errors.UniqueViolation as error:
            raise duplicate_email() from error
        return {"item": row, **self.sync()}

    def set_account_active(self, actor, account_id, is_active: bool):
        with self.database.transaction("CT") as conn:
            db.lock_operation(conn, "admin_account_status")
            if active_account(conn, actor)["role"] != "ADMIN":
                raise ApiError(403, "ADMIN_REQUIRED", "Chức năng chỉ dành cho quản trị viên.")
            row = conn.execute(
                f"SELECT {ACCOUNT_COLUMNS} FROM cinema.users WHERE id = %s", (account_id,)
            ).fetchone()
            if row is None:
                raise account_not_found()
            if row["is_active"] != is_active:
                if not is_active:
                    self._check_account_lock(conn, actor, row)
                row = conn.execute(f"""
                    UPDATE cinema.users SET is_active = %s WHERE id = %s RETURNING {ACCOUNT_COLUMNS}
                """, (is_active, account_id)).fetchone()
        return {"item": row, **self.sync()}

    def _check_account_lock(self, conn, actor, account):
        if account["role"] != "ADMIN":
            return
        if account["id"] == actor:
            raise ApiError(409, "CANNOT_LOCK_SELF", "Bạn không thể tự khóa tài khoản đang sử dụng.")
        has_other_admin = conn.execute("""
            SELECT EXISTS (
                SELECT 1 FROM cinema.users WHERE role = 'ADMIN' AND is_active AND id <> %s
            ) AS present
        """, (account["id"],)).fetchone()["present"]
        if not has_other_admin:
            raise ApiError(409, "LAST_ACTIVE_ADMIN", "Cần giữ ít nhất một quản trị viên đang hoạt động.")

    def reset_password(self, account_id, data: PasswordInput):
        password_hash = self.auth.hasher.hash(data.password.get_secret_value())
        with self.database.transaction("CT") as conn:
            row = conn.execute("""
                INSERT INTO cinema.user_credentials (user_id, password_hash)
                SELECT id, %s FROM cinema.users WHERE id = %s
                ON CONFLICT (user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash
                RETURNING user_id
            """, (password_hash, account_id)).fetchone()
            if row is None:
                raise account_not_found()
        return {"ok": True}

    def sync_status(self):
        with self.database.transaction("CT", snapshot=True) as source:
            movies = source.execute(f"SELECT {MOVIE_COLUMNS} FROM cinema.movies").fetchall()
            accounts = source.execute(f"SELECT {ACCOUNT_COLUMNS} FROM cinema.users").fetchall()
        try:
            with self.database.transaction("HCM", snapshot=True) as target:
                target_movies = {row["id"]: row for row in target.execute(f"SELECT {MOVIE_COLUMNS} FROM cinema.movies")}
                target_accounts = {row["id"]: row for row in target.execute(f"SELECT {ACCOUNT_COLUMNS} FROM cinema.users")}
        except (psycopg.Error, ApiError):
            return {"sync_pending": True}
        return {"sync_pending": any(target_movies.get(row["id"]) != row for row in movies)
                                or any(target_accounts.get(row["id"]) != row for row in accounts)}

    def sync(self):
        try:
            db.sync_catalog(self.database.settings)
        except (psycopg.Error, ValueError) as error:
            LOGGER.warning("Catalogue sync to PostgreSQL B failed (%s).", type(error).__name__)
            return {"sync_pending": True}
        return {"sync_pending": False}

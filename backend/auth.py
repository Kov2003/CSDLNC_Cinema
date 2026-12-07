from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID

import jwt
from pwdlib import PasswordHash

from scripts import db

from .models import ApiError, LoginRequest, LoginResponse
from .storage import Database


TOKEN_LIFETIME = 3600
ISSUER = "cinemabooking"
AUDIENCE = "cinemabooking-api"


def unauthorized() -> ApiError:
    return ApiError(401, "UNAUTHORIZED", "Thông tin đăng nhập hoặc phiên đăng nhập không hợp lệ.")


class Auth:
    def __init__(self, settings, database: Database):
        self.database = database
        self.secret = db.require(settings, "API_TOKEN_SECRET")
        if len(self.secret.encode("utf-8")) < 32:
            raise ValueError("API_TOKEN_SECRET must contain at least 32 bytes.")
        self.hasher = PasswordHash.recommended()
        self.dummy_hash = self.hasher.hash(token_urlsafe(32))

    def login(self, data: LoginRequest) -> LoginResponse:
        with self.database.transaction("CT") as conn:
            user = conn.execute("""
                SELECT u.id, u.email, u.display_name, u.role, credentials.password_hash
                FROM cinema.users AS u
                JOIN cinema.user_credentials AS credentials ON credentials.user_id = u.id
                WHERE u.email = %s AND u.is_active
            """, (data.email.strip().lower(),)).fetchone()

        password_hash = self.dummy_hash if user is None else user.pop("password_hash")
        if not self.hasher.verify(data.password.get_secret_value(), password_hash) or user is None:
            raise unauthorized()

        now = datetime.now(timezone.utc)
        encoded = jwt.encode(
            {"sub": str(user["id"]), "iss": ISSUER, "aud": AUDIENCE, "iat": now,
             "exp": now + timedelta(seconds=TOKEN_LIFETIME)},
            self.secret,
            algorithm="HS256",
        )
        return LoginResponse(access_token=encoded, expires_in=TOKEN_LIFETIME, user=user)

    def subject(self, token: str) -> UUID:
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                options={"require": ["sub", "iss", "aud", "iat", "exp"]},
            )
            return UUID(claims["sub"])
        except (jwt.InvalidTokenError, ValueError) as error:
            raise unauthorized() from error

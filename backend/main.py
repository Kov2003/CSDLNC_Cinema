from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import psycopg

from scripts import db

from .admin_catalog import AccountCreate, AccountInput, AdminCatalog, MovieInput, PasswordInput
from .admin_showtimes import AdminShowtimes, ShowtimeInput
from .auth import Auth, unauthorized
from .bookings import Bookings
from .catalog import Catalog
from .models import (
    ActiveStatus, ApiError, BookingResponse, Branch, CancelResponse, Cinema, ConfirmRequest,
    HistoryEntry, HoldRequest, HoldResponse, LoginRequest, LoginResponse,
    Movie, Revenue, SeatMap, Showtime,
)
from .redis_store import RedisStore
from .storage import Database, active_account


LOGGER = logging.getLogger(__name__)
NODE_BRANCHES = {"postgres-a": "CT", "postgres-b": "HCM"}
NodeName = Literal["postgres-a", "postgres-b", "redis-primary", "redis-replica"]
router = APIRouter()
admin_router = APIRouter(prefix="/admin", tags=["Quản trị"])
bearer = HTTPBearer(auto_error=False)


def seconds(settings, name, default):
    try:
        value = int(settings.get(name) or default)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer from 1 to 3600.") from error
    if not 1 <= value <= 3600:
        raise ValueError(f"{name} must be an integer from 1 to 3600.")
    return value


class Runtime:
    def __init__(self, settings):
        hold_ttl = seconds(settings, "HOLD_TTL_SECONDS", 300)
        cache_ttl = seconds(settings, "MOVIE_CACHE_TTL_SECONDS", 60)
        fdw_retry = seconds(settings, "REPORT_FDW_RETRY_SECONDS", 15)
        self.database = Database(settings)
        self.auth = Auth(settings, self.database)
        self.redis = RedisStore(settings)
        self.bookings = Bookings(self.database, self.redis, hold_ttl)
        self.catalog = Catalog(self.database, self.redis, cache_ttl, fdw_retry)
        self.admin_catalog = AdminCatalog(self.database, self.auth)
        self.admin_showtimes = AdminShowtimes(self.database)

    def node_health(self, node: NodeName):
        if node in NODE_BRANCHES:
            return self.database.health(NODE_BRANCHES[node])
        return self.redis.health(node.removeprefix("redis-"))


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


def get_subject(
    runtime: RuntimeDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    if credentials is None:
        raise unauthorized()
    return runtime.auth.subject(credentials.credentials)


UserDep = Annotated[UUID, Depends(get_subject)]


def require_admin(user: UserDep, runtime: RuntimeDep) -> UUID:
    with runtime.database.transaction("CT") as conn:
        if active_account(conn, user)["role"] != "ADMIN":
            raise ApiError(403, "ADMIN_REQUIRED", "Chức năng chỉ dành cho quản trị viên.")
    return user


AdminDep = Annotated[UUID, Depends(require_admin)]


@router.get("/health")
def health() -> dict:
    return {"status": "up"}


@router.get("/health/nodes")
def nodes(runtime: RuntimeDep) -> dict:
    return {node: runtime.node_health(node) for node in (*NODE_BRANCHES, "redis-primary", "redis-replica")}


@router.get("/health/nodes/{node}")
def node_health(node: NodeName, runtime: RuntimeDep) -> dict:
    return runtime.node_health(node)


@router.post("/auth/login")
def login(data: LoginRequest, runtime: RuntimeDep) -> LoginResponse:
    return runtime.auth.login(data)


@router.get("/movies", response_model=list[Movie])
def movies(response: Response, runtime: RuntimeDep, branch: Branch = "CT"):
    rows, cache_status = runtime.catalog.movies(branch)
    response.headers["X-Cache"] = cache_status
    return rows


@router.get("/cinemas", response_model=list[Cinema])
def cinemas(branch: Branch, runtime: RuntimeDep):
    return runtime.catalog.cinemas(branch)


@router.get("/showtimes", response_model=list[Showtime])
def showtimes(
    branch: Branch, runtime: RuntimeDep, movie_id: UUID | None = None, cinema_id: UUID | None = None,
    upcoming: bool = True,
):
    return runtime.catalog.showtimes(branch, movie_id, cinema_id, upcoming)


@router.get("/showtimes/{showtime_id}/seats")
def seats(showtime_id: UUID, branch: Branch, runtime: RuntimeDep) -> SeatMap:
    return runtime.catalog.seats(branch, showtime_id)


@router.post("/holds", status_code=201)
def hold(data: HoldRequest, user: UserDep, runtime: RuntimeDep) -> HoldResponse:
    return runtime.bookings.place_hold(user, data)


@router.delete("/holds/{hold_id}")
def cancel(hold_id: UUID, branch: Branch, user: UserDep, runtime: RuntimeDep) -> CancelResponse:
    return runtime.bookings.cancel(branch, user, hold_id)


@router.post("/bookings/confirm")
def confirm(
    data: ConfirmRequest, user: UserDep, runtime: RuntimeDep,
    key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> BookingResponse:
    return runtime.bookings.confirm(data.branch, user, data.hold_id, key)


def report_rows(response: Response, result):
    rows, missing = result
    if missing:
        # The rows are still valid, but only cover the branches whose node answered.
        response.headers["X-Missing-Branches"] = ",".join(missing)
    return rows


@router.get("/bookings/history", response_model=list[HistoryEntry])
def history(response: Response, user: UserDep, runtime: RuntimeDep, branch: Branch | None = None):
    return report_rows(response, runtime.catalog.history(user, branch))


@router.get("/reports/revenue", response_model=list[Revenue])
def revenue(response: Response, user: UserDep, runtime: RuntimeDep, branch: Branch | None = None):
    return report_rows(response, runtime.catalog.revenue(user, branch))


@admin_router.get("/movies")
def admin_movies(_admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.movies()


@admin_router.post("/movies", status_code=201)
def create_movie(data: MovieInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.create_movie(data)


@admin_router.patch("/movies/{movie_id}")
def update_movie(movie_id: UUID, data: MovieInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.update_movie(movie_id, data)


@admin_router.patch("/movies/{movie_id}/status")
def change_movie_status(movie_id: UUID, data: ActiveStatus, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.set_movie_active(movie_id, data.is_active)


@admin_router.get("/rooms")
def admin_rooms(branch: Branch, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_showtimes.rooms(branch)


@admin_router.get("/showtimes")
def admin_showtimes(branch: Branch, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_showtimes.showtimes(branch)


@admin_router.post("/showtimes", status_code=201)
def create_showtime(branch: Branch, data: ShowtimeInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_showtimes.create(branch, data)


@admin_router.patch("/showtimes/{showtime_id}")
def update_showtime(showtime_id: UUID, branch: Branch, data: ShowtimeInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_showtimes.update(branch, showtime_id, data)


@admin_router.delete("/showtimes/{showtime_id}")
def cancel_showtime(showtime_id: UUID, branch: Branch, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_showtimes.cancel(branch, showtime_id)


@admin_router.get("/accounts")
def admin_accounts(_admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.accounts()


@admin_router.post("/accounts", status_code=201)
def create_account(data: AccountCreate, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.create_account(data)


@admin_router.patch("/accounts/{account_id}")
def update_account(account_id: UUID, data: AccountInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.update_account(account_id, data)


@admin_router.patch("/accounts/{account_id}/status")
def change_account_status(account_id: UUID, data: ActiveStatus, admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.set_account_active(admin, account_id, data.is_active)


@admin_router.patch("/accounts/{account_id}/password")
def reset_account_password(account_id: UUID, data: PasswordInput, _admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.reset_password(account_id, data)


@admin_router.get("/catalog-sync")
def admin_sync_status(_admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.sync_status()


@admin_router.post("/catalog-sync")
def retry_catalog_sync(_admin: AdminDep, runtime: RuntimeDep):
    return runtime.admin_catalog.sync()


def error_response(error: ApiError):
    headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
    return JSONResponse(
        status_code=error.status, content={"detail": {"code": error.code, "message": str(error)}},
        headers=headers,
    )


async def handle_api_error(_request: Request, error: ApiError):
    return error_response(error)


async def handle_database_error(_request: Request, error: psycopg.Error):
    LOGGER.warning("PostgreSQL request failed, SQLSTATE %s (%s)", error.sqlstate, type(error).__name__)
    if isinstance(error, psycopg.OperationalError):
        return error_response(ApiError(503, "POSTGRES_UNAVAILABLE", "Node PostgreSQL chưa sẵn sàng."))
    return error_response(ApiError(500, "DATABASE_ERROR", "Yêu cầu PostgreSQL thất bại."))


async def handle_validation_error(_request: Request, error: RequestValidationError):
    errors = [{"location": list(item["loc"]), "type": item["type"]} for item in error.errors()]
    return JSONResponse(
        status_code=422,
        content={"detail": {"code": "INVALID_INPUT", "message": "Dữ liệu yêu cầu không hợp lệ.", "errors": errors}},
    )


def create_app(settings=None) -> FastAPI:
    if settings is None:
        env_file = Path(os.environ.get("CINEMA_ENV_FILE", db.ROOT / ".env"))
        settings = db.load_settings(env_file)

    @asynccontextmanager
    async def lifespan(application):
        application.state.runtime = Runtime(settings)
        try:
            yield
        finally:
            application.state.runtime.redis.close()
            application.state.runtime.database.close()

    application = FastAPI(title="CinemaBooking API", lifespan=lifespan)
    origins = [origin.strip() for origin in (settings.get("API_CORS_ORIGINS") or "").split(",") if origin.strip()]
    if origins:
        application.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            expose_headers=["X-Cache", "X-Missing-Branches"],
        )
    application.include_router(router)
    application.include_router(admin_router)
    application.add_exception_handler(ApiError, handle_api_error)
    application.add_exception_handler(psycopg.Error, handle_database_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)
    return application


app = create_app()

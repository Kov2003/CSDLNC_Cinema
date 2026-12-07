from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, field_validator


Branch = Literal["CT", "HCM"]
MAX_HOLD_SEATS = 8


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)


class Account(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: Literal["CUSTOMER", "ADMIN"]


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: Account


class ActiveStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool


class HoldRequest(BaseModel):
    branch: Branch
    showtime_id: UUID
    seat_ids: list[UUID] = Field(min_length=1, max_length=MAX_HOLD_SEATS)

    @field_validator("seat_ids")
    @classmethod
    def distinct_seats(cls, seat_ids: list[UUID]) -> list[UUID]:
        if len(set(seat_ids)) != len(seat_ids):
            raise ValueError("Các ghế trong yêu cầu phải khác nhau")
        return sorted(seat_ids)


class HoldResponse(BaseModel):
    hold_id: UUID
    branch: Branch
    showtime_id: UUID
    seat_ids: list[UUID]
    expires_at: datetime


class CancelResponse(BaseModel):
    hold_id: UUID
    status: Literal["CANCELED"] = "CANCELED"
    redis_cleanup_pending: bool


class ConfirmRequest(BaseModel):
    branch: Branch
    hold_id: UUID


class BookingResponse(BaseModel):
    booking_id: UUID
    hold_id: UUID
    branch: Branch
    showtime_id: UUID
    seat_ids: list[UUID]
    total_vnd: int
    confirmed_at: datetime
    redis_cleanup_pending: bool


class Movie(BaseModel):
    id: UUID
    title: str
    synopsis: str
    duration_minutes: int


class Cinema(BaseModel):
    id: UUID
    branch: Branch
    name: str
    address: str


class Showtime(BaseModel):
    showtime_id: UUID
    branch: Branch
    cinema_id: UUID
    cinema_name: str
    room_id: UUID
    room_name: str
    movie_id: UUID
    movie_title: str
    starts_at: datetime
    ends_at: datetime


class Seat(BaseModel):
    seat_id: UUID
    row_label: str
    seat_number: int
    price_vnd: int
    status: Literal["AVAILABLE", "HELD", "BOOKED"]
    hold_expires_at: datetime | None
    can_hold: bool


class SeatMap(BaseModel):
    branch: Branch
    showtime_id: UUID
    redis_available: bool
    seats: list[Seat]


class HistoryEntry(BaseModel):
    booking_id: UUID
    branch: Branch
    showtime_id: UUID
    movie_id: UUID
    confirmed_at: datetime
    paid_at: datetime
    tickets_sold: int
    amount_vnd: int


class Revenue(BaseModel):
    branch_code: Branch
    bookings: int
    tickets_sold: int
    revenue_vnd: int

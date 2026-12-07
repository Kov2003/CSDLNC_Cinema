CREATE TABLE cinema.branch_node (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    code text NOT NULL UNIQUE CHECK (code IN ('CT', 'HCM'))
);

CREATE TABLE cinema.users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL UNIQUE CHECK (email = lower(email) AND position('@' IN email) > 1),
    display_name text NOT NULL CHECK (length(btrim(display_name)) > 0),
    role text NOT NULL DEFAULT 'CUSTOMER' CHECK (role IN ('CUSTOMER', 'ADMIN')),
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE cinema.movies (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title text NOT NULL CHECK (length(btrim(title)) > 0),
    synopsis text NOT NULL DEFAULT '',
    duration_minutes smallint NOT NULL CHECK (duration_minutes > 0),
    is_active boolean NOT NULL DEFAULT true
);

CREATE TABLE cinema.cinemas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    branch_code text NOT NULL REFERENCES cinema.branch_node (code),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    address text NOT NULL CHECK (length(btrim(address)) > 0),
    UNIQUE (branch_code, name)
);

CREATE TABLE cinema.rooms (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    cinema_id uuid NOT NULL REFERENCES cinema.cinemas (id),
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    UNIQUE (cinema_id, name)
);

CREATE TABLE cinema.seats (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES cinema.rooms (id),
    row_label text NOT NULL CHECK (length(btrim(row_label)) > 0),
    seat_number smallint NOT NULL CHECK (seat_number > 0),
    UNIQUE (room_id, row_label, seat_number),
    UNIQUE (id, room_id)
);

CREATE TABLE cinema.showtimes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES cinema.rooms (id),
    movie_id uuid NOT NULL REFERENCES cinema.movies (id),
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (ends_at > starts_at),
    UNIQUE (room_id, starts_at),
    UNIQUE (id, room_id)
);

CREATE TABLE cinema.showtime_seats (
    showtime_id uuid NOT NULL,
    seat_id uuid NOT NULL,
    room_id uuid NOT NULL,
    price_vnd numeric(12, 0) NOT NULL CHECK (price_vnd > 0),
    status text NOT NULL DEFAULT 'AVAILABLE',
    hold_token uuid,
    hold_expires_at timestamptz,
    hold_user_id uuid REFERENCES cinema.users (id),
    PRIMARY KEY (showtime_id, seat_id),
    FOREIGN KEY (showtime_id, room_id) REFERENCES cinema.showtimes (id, room_id),
    FOREIGN KEY (seat_id, room_id) REFERENCES cinema.seats (id, room_id),
    CONSTRAINT showtime_seats_hold_fields CHECK (
        (status = 'HELD' AND hold_token IS NOT NULL
            AND hold_expires_at IS NOT NULL AND hold_user_id IS NOT NULL)
        OR
        (status IN ('AVAILABLE', 'BOOKED') AND hold_token IS NULL
            AND hold_expires_at IS NULL AND hold_user_id IS NULL)
    )
);

CREATE TABLE cinema.bookings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    showtime_id uuid NOT NULL REFERENCES cinema.showtimes (id),
    user_id uuid NOT NULL REFERENCES cinema.users (id),
    hold_token uuid NOT NULL UNIQUE,
    idempotency_key uuid NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    total_vnd numeric(12, 0) NOT NULL CHECK (total_vnd > 0),
    UNIQUE (user_id, idempotency_key),
    UNIQUE (id, showtime_id),
    UNIQUE (id, total_vnd)
);

CREATE TABLE cinema.booking_details (
    booking_id uuid NOT NULL,
    showtime_id uuid NOT NULL,
    seat_id uuid NOT NULL,
    price_vnd numeric(12, 0) NOT NULL CHECK (price_vnd > 0),
    PRIMARY KEY (showtime_id, seat_id),
    FOREIGN KEY (booking_id, showtime_id) REFERENCES cinema.bookings (id, showtime_id),
    FOREIGN KEY (showtime_id, seat_id) REFERENCES cinema.showtime_seats (showtime_id, seat_id)
);

CREATE TABLE cinema.payments (
    booking_id uuid PRIMARY KEY,
    amount_vnd numeric(12, 0) NOT NULL CHECK (amount_vnd > 0),
    paid_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    method text NOT NULL DEFAULT 'SIMULATED' CHECK (method = 'SIMULATED'),
    FOREIGN KEY (booking_id, amount_vnd) REFERENCES cinema.bookings (id, total_vnd)
);

CREATE INDEX showtimes_movie_start_idx ON cinema.showtimes (movie_id, starts_at);
CREATE INDEX showtimes_start_idx ON cinema.showtimes (starts_at);
CREATE INDEX showtime_seats_hold_token_idx ON cinema.showtime_seats (hold_token)
    WHERE status = 'HELD';
CREATE INDEX showtime_seats_expiry_idx ON cinema.showtime_seats (hold_expires_at)
    WHERE status = 'HELD';
CREATE INDEX bookings_user_confirmed_idx ON cinema.bookings (user_id, confirmed_at DESC);
CREATE INDEX bookings_showtime_idx ON cinema.bookings (showtime_id);
CREATE INDEX booking_details_booking_idx ON cinema.booking_details (booking_id);

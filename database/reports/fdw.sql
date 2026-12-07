CREATE FOREIGN TABLE IF NOT EXISTS cinema_remote.branch_node (
    code text
) SERVER cinema_hcm OPTIONS (schema_name 'cinema', table_name 'branch_node');

CREATE FOREIGN TABLE IF NOT EXISTS cinema_remote.local_showtimes (
    showtime_id uuid,
    branch_code text,
    cinema_id uuid,
    cinema_name text,
    room_id uuid,
    room_name text,
    movie_id uuid,
    movie_title text,
    starts_at timestamptz,
    ends_at timestamptz
) SERVER cinema_hcm OPTIONS (schema_name 'cinema', table_name 'local_showtimes');

CREATE FOREIGN TABLE IF NOT EXISTS cinema_remote.local_bookings (
    booking_id uuid,
    user_id uuid,
    branch_code text,
    cinema_id uuid,
    movie_id uuid,
    showtime_id uuid,
    confirmed_at timestamptz,
    paid_at timestamptz,
    amount_vnd numeric(12, 0),
    tickets_sold bigint
) SERVER cinema_hcm OPTIONS (schema_name 'cinema', table_name 'local_bookings');

CREATE OR REPLACE VIEW cinema.global_showtimes WITH (security_invoker = true) AS
SELECT showtime_id, branch_code, cinema_id, cinema_name, room_id, room_name,
       movie_id, movie_title, starts_at, ends_at
FROM cinema.local_showtimes
UNION ALL
SELECT showtime_id, branch_code, cinema_id, cinema_name, room_id, room_name,
       movie_id, movie_title, starts_at, ends_at
FROM cinema_remote.local_showtimes;

CREATE OR REPLACE VIEW cinema.global_bookings WITH (security_invoker = true) AS
SELECT booking_id, user_id, branch_code, cinema_id, movie_id, showtime_id,
       confirmed_at, paid_at, amount_vnd, tickets_sold
FROM cinema.local_bookings
UNION ALL
SELECT booking_id, user_id, branch_code, cinema_id, movie_id, showtime_id,
       confirmed_at, paid_at, amount_vnd, tickets_sold
FROM cinema_remote.local_bookings;

GRANT USAGE ON SCHEMA cinema_remote TO cinema_report;
GRANT USAGE ON FOREIGN SERVER cinema_hcm TO cinema_report;
GRANT SELECT ON cinema_remote.branch_node, cinema_remote.local_showtimes,
                cinema_remote.local_bookings TO cinema_report;
GRANT SELECT ON cinema.global_showtimes, cinema.global_bookings TO cinema_report;

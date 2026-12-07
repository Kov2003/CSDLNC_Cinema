INSERT INTO cinema.cinemas (id, branch_code, name, address)
SELECT md5('demo:cinema:' || code)::uuid, code,
       CASE code WHEN 'CT' THEN 'CinemaBooking Cần Thơ' ELSE 'CinemaBooking TP. HCM' END,
       CASE code WHEN 'CT' THEN 'Ninh Kiều, Cần Thơ' ELSE 'Quận 1, TP. HCM' END
FROM cinema.branch_node
ON CONFLICT (id) DO NOTHING;

INSERT INTO cinema.rooms (id, cinema_id, name)
SELECT md5('demo:room:' || code)::uuid, md5('demo:cinema:' || code)::uuid, 'Phòng 1'
FROM cinema.branch_node
ON CONFLICT (id) DO NOTHING;

INSERT INTO cinema.seats (id, room_id, row_label, seat_number)
SELECT md5('demo:seat:' || b.code || ':' || rows.label || seat.n)::uuid,
       md5('demo:room:' || b.code)::uuid, rows.label, seat.n
FROM cinema.branch_node AS b
CROSS JOIN (VALUES ('A'), ('B'), ('C'), ('D')) AS rows (label)
CROSS JOIN generate_series(1, 6) AS seat (n)
ON CONFLICT (id) DO NOTHING;

CREATE TEMP TABLE seed_showtimes ON COMMIT DROP AS
SELECT md5('demo:showtime:' || b.code || ':' || slot.n)::uuid AS id,
       md5('demo:room:' || b.code)::uuid AS room_id,
       CASE slot.n % 3
           WHEN 0 THEN md5('demo:movie:river')::uuid
           WHEN 1 THEN md5('demo:movie:lantern')::uuid
           ELSE md5('demo:movie:orbit')::uuid
       END AS movie_id,
       (date_trunc('day', COALESCE(first_show.starts_at + interval '1 day', statement_timestamp())
               AT TIME ZONE 'Asia/Ho_Chi_Minh')
           + CASE WHEN slot.n IN (1, 2) THEN slot.n ELSE -(slot.n + 1) END * interval '1 day'
           + interval '19 hours') AT TIME ZONE 'Asia/Ho_Chi_Minh' AS starts_at,
       slot.n NOT IN (1, 2) AS historical,
       CASE b.code WHEN 'CT' THEN 75000 ELSE 95000 END AS price_vnd
FROM cinema.branch_node AS b
LEFT JOIN cinema.showtimes AS first_show ON first_show.id = md5('demo:showtime:' || b.code || ':0')::uuid
CROSS JOIN generate_series(0, 2 + current_setting('cinema.seed_extra_showtimes')::integer) AS slot (n);

-- Inventory and sample sales are created only for newly inserted showtimes.
WITH new_showtimes AS (
    INSERT INTO cinema.showtimes (id, room_id, movie_id, starts_at, ends_at)
    SELECT sh.id, sh.room_id, sh.movie_id, sh.starts_at,
           sh.starts_at + make_interval(mins => m.duration_minutes)
    FROM seed_showtimes AS sh
    JOIN cinema.movies AS m ON m.id = sh.movie_id
    ON CONFLICT (id) DO NOTHING
    RETURNING id, room_id
), inventory AS (
    INSERT INTO cinema.showtime_seats (showtime_id, seat_id, room_id, price_vnd, status)
    SELECT sh.id, s.id, sh.room_id, fixture.price_vnd,
           CASE WHEN fixture.historical AND s.row_label = 'A' AND s.seat_number = 1
                THEN 'BOOKED' ELSE 'AVAILABLE' END
    FROM new_showtimes AS sh
    JOIN seed_showtimes AS fixture ON fixture.id = sh.id
    JOIN cinema.seats AS s ON s.room_id = sh.room_id
    RETURNING showtime_id, seat_id, price_vnd, status
), receipts AS (
    INSERT INTO cinema.bookings (id, showtime_id, user_id, hold_token, idempotency_key,
                                 confirmed_at, total_vnd)
    SELECT md5('demo:booking:' || seat.showtime_id)::uuid, seat.showtime_id,
           md5('demo:user:buyer')::uuid, md5('demo:token:' || seat.showtime_id)::uuid,
           md5('demo:confirm:' || seat.showtime_id)::uuid, sh.starts_at - interval '1 hour',
           seat.price_vnd
    FROM inventory AS seat
    JOIN seed_showtimes AS sh ON sh.id = seat.showtime_id
    WHERE seat.status = 'BOOKED'
    RETURNING id, showtime_id, confirmed_at, total_vnd
), tickets AS (
    INSERT INTO cinema.booking_details (booking_id, showtime_id, seat_id, price_vnd)
    SELECT b.id, b.showtime_id, seat.seat_id, seat.price_vnd
    FROM receipts AS b
    JOIN inventory AS seat ON seat.showtime_id = b.showtime_id AND seat.status = 'BOOKED'
    RETURNING booking_id
)
INSERT INTO cinema.payments (booking_id, amount_vnd, paid_at)
SELECT b.id, b.total_vnd, b.confirmed_at
FROM receipts AS b
JOIN tickets AS t ON t.booking_id = b.id;

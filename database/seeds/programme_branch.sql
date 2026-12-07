CREATE TEMP TABLE programme_venues ON COMMIT DROP AS
SELECT b.code AS branch_code, v.number, v.name, v.address,
       md5('programme:cinema:' || b.code || ':' || v.number)::uuid AS id
FROM cinema.branch_node AS b
JOIN (VALUES
    ('CT', 1, 'CinemaBooking Bình Thủy', 'Bình Thủy, Cần Thơ'),
    ('CT', 2, 'CinemaBooking Hưng Phú', 'Hưng Phú, Cần Thơ'),
    ('HCM', 1, 'CinemaBooking Thủ Đức', 'Thủ Đức, TP. HCM'),
    ('HCM', 2, 'CinemaBooking Quận 7', 'Quận 7, TP. HCM')
) AS v (branch_code, number, name, address) ON v.branch_code = b.code;

INSERT INTO cinema.cinemas (id, branch_code, name, address)
SELECT id, branch_code, name, address FROM programme_venues
ON CONFLICT DO NOTHING;

INSERT INTO cinema.rooms (id, cinema_id, name)
SELECT md5('programme:room:' || c.id)::uuid, c.id, 'Phòng 1'
FROM programme_venues AS v
JOIN cinema.cinemas AS c ON c.branch_code = v.branch_code AND c.name = v.name
ON CONFLICT DO NOTHING;

CREATE TEMP TABLE programme_rooms ON COMMIT DROP AS
SELECT r.id, v.branch_code, v.number
FROM programme_venues AS v
JOIN cinema.cinemas AS c ON c.branch_code = v.branch_code AND c.name = v.name
JOIN cinema.rooms AS r ON r.cinema_id = c.id AND r.name = 'Phòng 1'
UNION ALL
SELECT r.id, b.code, 0
FROM cinema.branch_node AS b
JOIN cinema.rooms AS r ON r.id = md5('demo:room:' || b.code)::uuid;

INSERT INTO cinema.seats (id, room_id, row_label, seat_number)
SELECT md5('programme:seat:' || r.id || ':' || rows.label || seat.n)::uuid,
       r.id, rows.label, seat.n
FROM programme_rooms AS r
CROSS JOIN (VALUES ('A'), ('B'), ('C'), ('D'), ('E')) AS rows (label)
CROSS JOIN generate_series(1, 8) AS seat (n)
WHERE r.number > 0
ON CONFLICT DO NOTHING;

WITH movies AS (
    SELECT m.id, m.duration_minutes, row_number() OVER (ORDER BY preferred.position) AS position,
           count(*) OVER () AS movie_count
    FROM jsonb_array_elements_text(current_setting('cinema.programme_movie_ids')::jsonb)
         WITH ORDINALITY AS preferred (movie_id, position)
    JOIN cinema.movies AS m ON m.id = preferred.movie_id::uuid
), slots AS (
    SELECT r.id AS room_id, r.branch_code, r.number AS venue_number, d.day::date AS show_date,
           slot.number AS slot_number,
           (d.day::date + CASE WHEN r.number = 0 THEN slot.original_start ELSE slot.new_venue_start END)
               AT TIME ZONE 'Asia/Ho_Chi_Minh' AS starts_at
    FROM programme_rooms AS r
    CROSS JOIN generate_series(
        current_setting('cinema.programme_start')::date::timestamp,
        current_setting('cinema.programme_end')::date::timestamp,
        interval '1 day'
    ) AS d (day)
    -- The original room can already have sample showtimes at 19:00.
    CROSS JOIN (VALUES
        (0, time '08:45', time '10:15'),
        (1, time '12:15', time '14:30'),
        (2, time '15:45', time '19:15')
    ) AS slot (number, original_start, new_venue_start)
), schedule AS (
    SELECT md5('programme:showtime:' || s.room_id || ':' || to_char(s.show_date, 'YYYY-MM-DD')
               || ':' || s.slot_number)::uuid AS id,
           s.room_id, m.id AS movie_id, s.starts_at,
           s.starts_at + make_interval(mins => m.duration_minutes) AS ends_at
    FROM slots AS s
    JOIN movies AS m ON m.position = 1 + mod(
        extract(julian FROM s.show_date)::bigint * 3 + s.venue_number * 4 + s.slot_number
            + CASE s.branch_code WHEN 'CT' THEN 0 ELSE 2 END,
        m.movie_count
    )
), new_showtimes AS (
    INSERT INTO cinema.showtimes (id, room_id, movie_id, starts_at, ends_at)
    SELECT s.id, s.room_id, s.movie_id, s.starts_at, s.ends_at
    FROM schedule AS s
    WHERE NOT EXISTS (
        SELECT 1 FROM cinema.showtimes AS existing
        WHERE existing.room_id = s.room_id
          AND existing.canceled_at IS NULL
          AND existing.starts_at < s.ends_at
          AND existing.ends_at > s.starts_at
    )
    ON CONFLICT DO NOTHING
    RETURNING id, room_id
)
INSERT INTO cinema.showtime_seats (showtime_id, seat_id, room_id, price_vnd)
SELECT sh.id, seat.id, sh.room_id, CASE r.branch_code WHEN 'CT' THEN 75000 ELSE 95000 END
FROM new_showtimes AS sh
JOIN programme_rooms AS r ON r.id = sh.room_id
JOIN cinema.seats AS seat ON seat.room_id = sh.room_id;

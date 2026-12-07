ALTER TABLE cinema.showtimes
    ADD COLUMN canceled_at timestamptz,
    ADD CONSTRAINT showtime_cancel_before_start
        CHECK (canceled_at IS NULL OR canceled_at < starts_at),
    DROP CONSTRAINT showtimes_room_id_starts_at_key;

CREATE UNIQUE INDEX showtimes_open_room_start_idx
    ON cinema.showtimes (room_id, starts_at) WHERE canceled_at IS NULL;

CREATE OR REPLACE VIEW cinema.local_showtimes AS
SELECT sh.id AS showtime_id, c.branch_code, c.id AS cinema_id, c.name AS cinema_name,
       r.id AS room_id, r.name AS room_name, m.id AS movie_id, m.title AS movie_title,
       sh.starts_at, sh.ends_at
FROM cinema.showtimes AS sh
JOIN cinema.rooms AS r ON r.id = sh.room_id
JOIN cinema.cinemas AS c ON c.id = r.cinema_id
JOIN cinema.movies AS m ON m.id = sh.movie_id
WHERE sh.canceled_at IS NULL;

CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Two open showtimes in one room may touch but never overlap.
ALTER TABLE cinema.showtimes
    ADD CONSTRAINT showtimes_open_room_no_overlap
        EXCLUDE USING gist (room_id WITH =, tstzrange(starts_at, ends_at) WITH &&)
        WHERE (canceled_at IS NULL);

-- The exclusion constraint also rejects two open showtimes with the same start.
DROP INDEX cinema.showtimes_open_room_start_idx;

CREATE TABLE cinema.holds (
    token uuid PRIMARY KEY,
    showtime_id uuid NOT NULL REFERENCES cinema.showtimes (id),
    user_id uuid NOT NULL REFERENCES cinema.users (id),
    seat_ids uuid[] NOT NULL CHECK (
        array_ndims(seat_ids) = 1
        AND cardinality(seat_ids) BETWEEN 1 AND 8
        AND array_position(seat_ids, NULL) IS NULL
    ),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    canceled_at timestamptz CHECK (canceled_at >= created_at AND canceled_at < expires_at)
);

CREATE TABLE cinema.user_credentials (
    user_id uuid PRIMARY KEY REFERENCES cinema.users (id),
    password_hash text NOT NULL CHECK (password_hash <> '')
);

CREATE TABLE cinema.movie_cache_version (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    version uuid NOT NULL DEFAULT gen_random_uuid()
);

INSERT INTO cinema.movie_cache_version DEFAULT VALUES;

CREATE FUNCTION cinema.rotate_movie_cache_version()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
BEGIN
    UPDATE cinema.movie_cache_version SET version = gen_random_uuid();
    RETURN NULL;
END;
$$;

REVOKE EXECUTE ON FUNCTION cinema.rotate_movie_cache_version() FROM PUBLIC;

CREATE TRIGGER movie_catalog_changed
AFTER INSERT OR UPDATE OR DELETE ON cinema.movies
FOR EACH ROW EXECUTE FUNCTION cinema.rotate_movie_cache_version();

CREATE TRIGGER movie_catalog_truncated
AFTER TRUNCATE ON cinema.movies
FOR EACH STATEMENT EXECUTE FUNCTION cinema.rotate_movie_cache_version();

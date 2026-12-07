CREATE VIEW cinema.effective_showtime_seats AS
SELECT showtime_id, seat_id, room_id, price_vnd,
       CASE WHEN status = 'HELD' AND hold_expires_at <= statement_timestamp()
            THEN 'AVAILABLE' ELSE status END AS status,
       CASE WHEN status = 'HELD' AND hold_expires_at > statement_timestamp()
            THEN hold_expires_at END AS hold_expires_at
FROM cinema.showtime_seats;

CREATE VIEW cinema.local_showtimes AS
SELECT sh.id AS showtime_id, c.branch_code, c.id AS cinema_id, c.name AS cinema_name,
       r.id AS room_id, r.name AS room_name, m.id AS movie_id, m.title AS movie_title,
       sh.starts_at, sh.ends_at
FROM cinema.showtimes AS sh
JOIN cinema.rooms AS r ON r.id = sh.room_id
JOIN cinema.cinemas AS c ON c.id = r.cinema_id
JOIN cinema.movies AS m ON m.id = sh.movie_id;

CREATE VIEW cinema.local_bookings AS
SELECT b.id AS booking_id, b.user_id, sh.branch_code, sh.cinema_id, sh.movie_id,
       sh.showtime_id, b.confirmed_at, p.paid_at, p.amount_vnd, COUNT(*) AS tickets_sold
FROM cinema.bookings AS b
JOIN cinema.local_showtimes AS sh ON sh.showtime_id = b.showtime_id
JOIN cinema.payments AS p ON p.booking_id = b.id
JOIN cinema.booking_details AS d ON d.booking_id = b.id
GROUP BY b.id, sh.branch_code, sh.cinema_id, sh.movie_id, sh.showtime_id,
         p.paid_at, p.amount_vnd;

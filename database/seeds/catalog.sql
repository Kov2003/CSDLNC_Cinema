INSERT INTO cinema.movies (id, title, synopsis, duration_minutes)
VALUES
    (md5('demo:movie:river')::uuid, 'Dòng Sông Ánh Sáng',
     'Một chuyến đi về miền sông nước.', 105),
    (md5('demo:movie:lantern')::uuid, 'Lời Hẹn Đèn Lồng',
     'Hai người bạn gặp lại nhau trong đêm hội.', 96),
    (md5('demo:movie:orbit')::uuid, 'Chuyến Tàu Quỹ Đạo',
     'Một đội thám hiểm khởi hành từ trạm vũ trụ.', 112)
ON CONFLICT (id) DO NOTHING;

INSERT INTO cinema.users AS target (id, email, display_name, role)
SELECT md5('demo:user:' || COALESCE(legacy_key, email))::uuid, email, display_name, role
FROM (VALUES
    ('buyer@example.test', 'Nguyễn Thanh Hà', 'CUSTOMER', 'buyer'),
    ('admin@example.test', 'Quản trị CinemaBooking', 'ADMIN', 'admin'),
    ('ct.admin@example.test', 'Quản trị Cần Thơ', 'ADMIN', NULL),
    ('ct.user1@example.test', 'Nguyễn Minh Anh', 'CUSTOMER', NULL),
    ('ct.user2@example.test', 'Trần Hoàng Nam', 'CUSTOMER', NULL),
    ('ct.user3@example.test', 'Lê Khánh Linh', 'CUSTOMER', NULL),
    ('ct.user4@example.test', 'Phạm Nhật Minh', 'CUSTOMER', NULL),
    ('hcm.admin@example.test', 'Quản trị TP. Hồ Chí Minh', 'ADMIN', NULL),
    ('hcm.user1@example.test', 'Võ Phương Thảo', 'CUSTOMER', NULL),
    ('hcm.user2@example.test', 'Đặng Quốc Huy', 'CUSTOMER', NULL),
    ('hcm.user3@example.test', 'Bùi Ngọc Mai', 'CUSTOMER', NULL),
    ('hcm.user4@example.test', 'Đỗ Thanh Tùng', 'CUSTOMER', NULL)
) AS seed (email, display_name, role, legacy_key)
ON CONFLICT (id) DO UPDATE SET display_name = EXCLUDED.display_name
WHERE target.email = EXCLUDED.email
  AND (target.email, target.display_name) IN (
      ('buyer@example.test', 'Khách demo'),
      ('admin@example.test', 'Quản trị demo')
  );

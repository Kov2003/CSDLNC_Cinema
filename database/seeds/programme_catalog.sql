-- Danh sách tham chiếu từ lịch chiếu CGV Vincom Landmark 81 ngày 06/12/2026.
-- https://moveek.com/rap/cgv-vincom-landmark-81?date=2026-12-06
-- Tên Con Mắt Thứ Ba đối chiếu trailer của CGV; thời lượng theo BHD Star.
-- https://www.youtube.com/watch?v=_BHUciHkp6M
-- https://v2.bhdstar.vn/phim/soi-chi-do/
WITH catalogue (slug, title, synopsis, duration_minutes) AS (
    VALUES
        ('bat-ca-ba-tay', 'Bắt Cá Ba Tay', 'Phim tình cảm xoay quanh những rắc rối trong các mối quan hệ.', 119),
        ('cliff-booth', 'Những Thảm Họa Phiêu Lưu Mới Của Cliff Booth',
         'Một cuộc phiêu lưu mang màu sắc hài đen của Cliff Booth.', 141),
        ('con-mat-thu-ba', 'Con Mắt Thứ Ba',
         'Những câu chuyện về thế giới tâm linh dẫn tới một chuỗi biến cố kinh hoàng.', 125),
        ('dau-truong-sinh-tu', 'Đấu Trường Sinh Tử: Bình Minh Ngày Chiêu Quân',
         'Một chương mới trong thế giới Panem và Đấu Trường Sinh Tử.', 158),
        ('diem-mu', 'Điểm Mù', 'Phim tài liệu.', 174),
        ('hexed', 'Hexed: Thế Giới Phép Thuật', 'Chuyến phiêu lưu hoạt hình trong một thế giới phép thuật.', 110),
        ('me-min', 'Mẹ Mìn: Giao Kèo Với Quỷ', 'Phim bí ẩn và chính kịch về một giao kèo đầy hệ lụy.', 113),
        ('trai-giam-hanh-phuc', 'Trại Giam Hạnh Phúc', 'Câu chuyện gia đình mang màu sắc hài và chính kịch.', 127),
        ('tuy-dao-doc-hanh', 'Túy Đao Độc Hành', 'Phim hành động võ thuật.', 92),
        ('wildwood', 'Wildwood: Lời Tiên Tri Của Khu Rừng',
         'Chuyến phiêu lưu hoạt hình trong một khu rừng kỳ ảo.', 132)
), programme_movies AS (
    SELECT md5('programme:movie:' || slug)::uuid AS id, slug, title, synopsis, duration_minutes
    FROM catalogue
), inserted AS (
    INSERT INTO cinema.movies (id, title, synopsis, duration_minutes)
    SELECT id, title, synopsis, duration_minutes
    FROM programme_movies
    ON CONFLICT (id) DO NOTHING
)
SELECT json_agg(id ORDER BY slug)::text
FROM programme_movies;

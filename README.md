# CinemaBooking

Hệ thống đặt vé xem phim phân tán trên hai chi nhánh Cần Thơ (CT) và TP. HCM, minh họa
phân mảnh ngang, nhân bản danh mục, truy vấn liên node bằng `postgres_fdw` và giữ ghế
bằng Redis có Sentinel tự chuyển đổi dự phòng.

## Kiến trúc

Bốn máy Windows nối với nhau qua Tailscale, không dùng Docker. PostgreSQL chạy thẳng trên Windows.
Redis và Sentinel chạy trong Ubuntu WSL.

| Máy | Thành phần | Vai trò |
|---|---|---|
| M1 | PostgreSQL A, API, frontend · WSL: Redis Sentinel 1 | Dữ liệu chi nhánh CT, bản gốc danh mục phim và tài khoản, báo cáo toàn hệ thống |
| M2 | PostgreSQL B | Dữ liệu chi nhánh HCM, bản sao danh mục |
| M3 | WSL: Redis Primary, Redis Sentinel 2 | Khóa giữ ghế có TTL, cache danh sách phim |
| M4 | WSL: Redis Replica, Redis Sentinel 3 | Bản sao Redis, được Sentinel nâng lên Primary khi M3 lỗi |

Cài từ đầu: mỗi máy chạy một script trong PowerShell Administrator, ví dụ
`powershell -ExecutionPolicy Bypass -File setup\M2.ps1`. Thứ tự phối hợp giữa 4 máy và các bước
chi tiết: xem [TRIEN_KHAI.md](TRIEN_KHAI.md). Bản tóm tắt lệnh: [setup.txt](setup.txt).

```
Trình duyệt ──► web :8080 (/api) ──► FastAPI ──┬─► PostgreSQL A (CT)  ──postgres_fdw──► PostgreSQL B
                                              ├─► PostgreSQL B (HCM)
                                              └─► Redis Primary (tìm qua 3 Sentinel, quorum 2)
```

- **Phân mảnh ngang:** rạp, phòng, ghế, suất chiếu, lượt giữ và vé chỉ nằm trên node của chi
  nhánh. Bảng `cinema.branch_node` ghi node đang là CT hay HCM, và mọi kết nối đều kiểm tra lại.
- **Nhân bản:** `movies` và `users` được ghi trên A rồi đồng bộ một chiều sang B
  (`db.py sync-catalog`, và tự động sau mỗi thay đổi ở trang quản trị). Mật khẩu chỉ lưu trên A.
- **Báo cáo toàn hệ thống:** view `cinema.global_showtimes` và `cinema.global_bookings` trên A
  gộp dữ liệu cục bộ với bảng ngoại của B bằng `UNION ALL`.
- **Giữ ghế:** script Lua chiếm khóa Redis cho mọi ghế cùng lúc, sau đó PostgreSQL khóa các dòng
  ghế (`FOR UPDATE`) và ghi lượt giữ. PostgreSQL là nguồn dữ liệu chuẩn, nên khóa Redis bị mất khi
  failover không thể gây bán trùng. Khóa chính `booking_details (showtime_id, seat_id)` là chốt
  chặn cuối cùng.
- **Xác nhận đặt vé** dùng header `Idempotency-Key`. Gửi lại cùng khóa sẽ nhận lại đơn đã tạo.

## Cấu trúc thư mục

| Đường dẫn | Nội dung |
|---|---|
| `backend/` | FastAPI: xác thực JWT, đặt vé, danh mục, quản trị, báo cáo |
| `frontend/` | React 19 + Vite + Tailwind |
| `database/migrations/` | Schema, áp theo thứ tự và lưu checksum trong `cinema.schema_migrations` |
| `database/seeds/` | Dữ liệu demo và lịch chiếu |
| `database/reports/fdw.sql` | Bảng ngoại và view toàn hệ thống trên A |
| `setup/` | Script cài từ đầu cho từng máy (`M1.ps1` đến `M4.ps1`), chia sẻ `.env`, khởi động hệ thống |
| `infra/postgres/setup-node.ps1` | Dựng PostgreSQL A hoặc B trên Windows: user, database UTF8, pg_hba, firewall |
| `infra/redis/` | Script Lua giữ ghế; `install-node.sh` cài Redis/Sentinel thành dịch vụ systemd trong WSL |
| `scripts/init_env.py` | Tạo `.env` và tự sinh mật khẩu |
| `scripts/preflight.py` | Kiểm tra kết nối và cấu hình của cả 7 endpoint qua Tailscale |
| `scripts/db.py` | Migrate, seed, đồng bộ danh mục, cấu hình FDW, chạy báo cáo |
| `scripts/programme.py` | Sinh lịch chiếu theo khoảng ngày cho cả hai chi nhánh |

## Yêu cầu

- Tailscale trên cả 4 máy (và trong Ubuntu WSL của M1, M3, M4).
- PostgreSQL 16 cho Windows (bộ cài EDB, đã kèm `postgres_fdw`, `btree_gist`). Database dùng mã hóa UTF8.
- Ubuntu 24.04 trên WSL 2 có systemd, Redis 7 từ Ubuntu.
- Trên M1: Python 3.12, Node.js 24 với pnpm 11 để build frontend.

## Cấu hình

```sh
python scripts/init_env.py --m1 <IP> --m2 <IP> --m1-wsl <IP> --m3-wsl <IP> --m4-wsl <IP>
```

Script chép `.env.example` thành `.env`, điền 5 địa chỉ Tailscale và tự sinh mọi mật khẩu. Cả 4
máy dùng cùng một file `.env`. Các địa chỉ dịch vụ được suy ra từ 5 IP này, ví dụ
`POSTGRES_B_CLIENT_HOST=${M2_IP}`.

## Khởi tạo cơ sở dữ liệu

Chạy trên M1 sau khi PostgreSQL A, B và Redis đã sẵn sàng, và `python scripts/preflight.py` báo OK:

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt

python scripts/db.py migrate                    # schema và login riêng theo mục đích trên A và B
python scripts/db.py seed                       # phim, tài khoản, rạp và suất mẫu
python -m scripts.programme --start 2026-12-06 --end 2026-12-31
python scripts/db.py configure-fdw              # A đọc B qua postgres_fdw
python scripts/db.py seed-demo-auth             # mật khẩu cho các tài khoản demo
python scripts/db.py report global revenue      # kiểm tra báo cáo liên node
```

Các lệnh đều chạy lại được nhiều lần. Migration đã áp dụng thì không được sửa: `migrate` sẽ báo
lỗi khi checksum thay đổi.

Báo cáo có ba phạm vi `local`, `remote`, `global` và bốn loại `showtimes`, `revenue`,
`movie-ranking`, `history` (cần `--user-id`). Thêm `--explain` để xem kế hoạch thực thi.

## Chạy API và web trên M1

```sh
.venv/Scripts/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --root-path /api
cd frontend && pnpm install && pnpm build && pnpm serve     # http://<IP M1>:8080
```

`pnpm serve` phục vụ bản build và chuyển tiếp `/api` tới FastAPI ở cổng 8000.

## Chạy API và frontend để phát triển

```sh
.venv/Scripts/python -m uvicorn backend.main:app --port 8000
cd frontend && pnpm install && pnpm dev     # http://127.0.0.1:5173, proxy /api tới cổng 8000
```

API đọc `.env` ở thư mục gốc. Có thể đổi đường dẫn bằng biến `CINEMA_ENV_FILE`.

## Tài khoản demo

`buyer@example.test` (khách) và `admin@example.test` (quản trị), cùng các tài khoản
`ct.*@example.test` và `hcm.*@example.test`. Mật khẩu lấy từ `DEMO_CUSTOMER_PASSWORD` và
`DEMO_ADMIN_PASSWORD`.

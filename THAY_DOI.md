# Tóm tắt thay đổi: từ Docker sang 4 máy thật qua Tailscale

## Lý do

Đề bài yêu cầu hệ thống chạy trên các máy riêng của thành viên và không dùng Docker. Trước đây,
4 "node" là các container trên cùng một máy. Nay mỗi máy cài thẳng phần mềm của mình và nối với
nhau qua mạng Tailscale. Logic nghiệp vụ, schema, migration và dữ liệu mẫu **không đổi**.

## Kiến trúc mới

| Máy | Windows | Ubuntu WSL |
|---|---|---|
| M1 | PostgreSQL A (CT), API, web | Sentinel 1 |
| M2 | PostgreSQL B (HCM) | — |
| M3 | — | Redis Primary, Sentinel 2 |
| M4 | — | Redis Replica, Sentinel 3 |

- Redis chạy trong WSL vì Redis không có bản chính thức cho Windows. Các script cần ACL user của
  Redis 7, nên bản Redis 5 port sang Windows không dùng được.
- Ubuntu WSL cài Tailscale riêng (có IP riêng), nên không phải chỉnh firewall Hyper-V hay chuyển
  tiếp cổng của WSL.
- Vẫn giữ 3 Sentinel, quorum 2: mất bất kỳ máy nào trong M1, M3, M4 thì 2 Sentinel còn lại vẫn đủ
  đa số để failover.

## File đã xóa

| File | Lý do |
|---|---|
| `compose.yaml`, `compose.app.yaml` | Không dùng Docker Compose nữa |
| `backend/Dockerfile`, `backend/Dockerfile.dockerignore` | API chạy thẳng bằng uvicorn trên M1 |
| `frontend/Dockerfile`, `frontend/.dockerignore`, `frontend/nginx.conf` | Web chạy bằng `pnpm serve` (Vite preview đã có proxy `/api`). nginx.conf dùng DNS nội bộ Docker. |
| `infra/redis/healthcheck.sh` | Healthcheck riêng của Docker, thay bằng `scripts/preflight.py` |

Muốn xem lại, các file vẫn còn trong lịch sử git.

## File mới

| File | Nội dung |
|---|---|
| `infra/postgres/setup-node.ps1` | Dựng PostgreSQL A hoặc B trên Windows: tạo `cinema_admin` (superuser, vì `postgres_fdw` cần), database UTF8 locale C (tránh mã hóa WIN1258 trên Windows tiếng Việt), `listen_addresses='*'`, khối `pg_hba.conf` cho dải Tailscale, khởi động lại dịch vụ, mở firewall cổng 5432 chỉ cho `100.64.0.0/10`. Chạy lại được nhiều lần. |
| `infra/redis/install-node.sh` | Cài Redis 7 trong Ubuntu WSL, đọc `.env` (bỏ CRLF), tạo dịch vụ systemd `cinema-redis` / `cinema-sentinel` theo vai trò M1, M3, M4. Kiểm tra IP trong `.env` có khớp IP Tailscale của WSL. Có `--reset` để xóa trạng thái failover đã lưu. |
| `scripts/init_env.py` | Tạo `.env` từ `.env.example`, điền 5 IP Tailscale và tự sinh mật khẩu đúng ràng buộc của Redis. Chỉ cần thư viện chuẩn Python. |
| `scripts/preflight.py` | Kiểm tra 7 endpoint (PostgreSQL A/B, Redis Primary/Replica, 3 Sentinel): độ trễ TCP, đăng nhập, mã hóa UTF8, đúng chi nhánh, FDW, vai trò replication, quorum Sentinel. `--tcp` chỉ thử cổng. |
| `TRIEN_KHAI.md` | Hướng dẫn từng máy, thứ tự bật máy, kịch bản demo lỗi nút, xử lý lỗi thường gặp |
| `THAY_DOI.md` | File này |

## File đã sửa

| File | Thay đổi |
|---|---|
| `.env.example` | Viết lại: 5 IP (`M1_IP`, `M2_IP`, `M1_WSL_IP`, `M3_WSL_IP`, `M4_WSL_IP`). Các địa chỉ dịch vụ suy ra từ 5 IP này bằng `${...}`. Thêm `REDIS_SENTINEL_{1,2,3}_HOST`, `REDIS_SENTINEL_DOWN_AFTER_MS`, `REDIS_TIMEOUT_SECONDS`. Bỏ `NODE_*_IP`, `*_BIND_IP`, `APP_*`, `FRONTEND_*`. Mọi cổng về mặc định (5432, 6379, 26379) vì mỗi dịch vụ ở một máy riêng. |
| `infra/redis/start.sh`, `sentinel.sh` | Bỏ `docker-entrypoint.sh` và `chown`. Thư mục dữ liệu lấy từ `REDIS_DATA_DIR` (mặc định `/var/lib/cinemabooking/...`). Cổng lấy theo cổng announce. `down-after-milliseconds` đọc từ `.env` (mặc định 5000, trước là 3000 cứng), `failover-timeout` 30000. Lý do: qua Tailscale độ trễ cao hơn, dễ failover giả. |
| `backend/redis_store.py` | Bỏ `LoopbackSentinel` (chỉ để đổi `host.docker.internal`). Sentinel lấy từ `REDIS_SENTINEL_{n}_HOST`, thiếu thì báo lỗi ngay khi khởi động. Timeout Redis đọc từ `REDIS_TIMEOUT_SECONDS` (mặc định 2 s, trước là 0.7 s cứng). |
| `scripts/db.py` | Cổng mặc định của B đổi từ 5433 thành 5432. FDW không còn mặc định trỏ tới `postgres-b` (tên trong Docker) mà dùng `POSTGRES_B_FDW_HOST` hoặc `POSTGRES_B_CLIENT_HOST`. |
| `frontend/package.json` | Thêm lệnh `pnpm serve` (`vite preview` trên `0.0.0.0:8080`) |
| `README.md`, `setup.txt` | Cập nhật theo cách chạy mới, bỏ phần Docker |

## Những gì cần biết khi chuyển sang

- **`.env` cũ không dùng được nữa.** Hãy tạo lại bằng `scripts/init_env.py`.
- Các file chưa chạy thử được trên máy thật (trong lúc refactor không có 4 máy và WSL):
  `setup-node.ps1` đã qua parser của PowerShell; các script `.sh` đã qua `sh -n`; `init_env.py`,
  `preflight.py --tcp` và phần đọc cấu hình của backend đã chạy thử. Hãy chạy `preflight.py` sau
  mỗi bước cài đặt.
- Thay đổi chưa commit. Sau khi commit và push, các thành viên chỉ cần `git pull`.

## Báo cáo toàn hệ thống khi B mất kết nối

**Trước đây:** `GET /reports/revenue` và `GET /bookings/history` (không truyền `branch`) query view
`cinema.global_*` trên A, view này `UNION ALL` với bảng ngoại của B qua `postgres_fdw`. Khi B tắt,
cả câu query lỗi, API trả 503 "Node PostgreSQL chưa sẵn sàng" (dễ hiểu nhầm là A lỗi), và trang
báo cáo không hiện gì, kể cả phần dữ liệu Cần Thơ vẫn còn trên A.

**Bây giờ:** báo cáo vẫn chạy, nhưng chỉ gồm chi nhánh còn sống và có đánh dấu rõ.

| File | Thay đổi |
|---|---|
| `backend/catalog.py` | Thêm `global_report()`: chạy query `global` trong một SAVEPOINT. Nếu FDW lỗi (lỗi `OperationalError` do server A báo, ví dụ 08001 không kết nối được B), rollback về savepoint, chạy lại bằng query `local` của A trên cùng kết nối và trả kèm `["HCM"]`. Nếu chính kết nối tới A hỏng (lỗi không có SQLSTATE), lỗi vẫn được ném ra như cũ (503). `revenue` và `history` trả `(rows, missing)`. |
| `backend/main.py` | Hai route trên gắn header `X-Missing-Branches: HCM` khi thiếu dữ liệu. JSON giữ nguyên cấu trúc. Header được thêm vào `expose_headers` của CORS. |
| `frontend/src/api.ts` | Tách phần gửi request thành `send()`. Thêm `requestReport()`, trả `{ data, missing }` với `missing` đọc từ header. `request()` dùng như cũ. |
| `frontend/src/reporting.tsx`, `styles.css` | Component `MissingBranches` và class `.notice-warning`: dòng cảnh báo màu vàng. |
| `frontend/src/Dashboard.tsx`, `History.tsx` | Gọi `requestReport()`, hiện cảnh báo phía trên bảng khi thiếu chi nhánh. |

Lệnh `db.py report global ...` **cố ý giữ nguyên** (vẫn lỗi khi B tắt), để demo đối chiếu "truy vấn
phân tán thuần" với "ứng dụng có xử lý lỗi nút".

**Lập luận CAP cho báo cáo:**
- Báo cáo chỉ đọc nên ưu tiên **Availability**: trả số liệu thiếu nhưng đánh dấu rõ.
- Đặt vé HCM vẫn **từ chối** khi B tắt, tức ưu tiên **Consistency**: ghế HCM chỉ nằm trên B, bán
  khi không có B có thể bán trùng.
- Mất A thì mất cả đăng nhập (mật khẩu chỉ lưu trên A) và FDW: A là điểm lỗi đơn của thiết kế.

### Circuit breaker cho FDW

Nếu chỉ có cơ chế lùi ở trên, mỗi lần mở báo cáo khi B tắt vẫn phải chờ khoảng 4 s cho FDW hết
`connect_timeout` rồi mới lùi về dữ liệu CT. Circuit breaker trong `Catalog.global_report()` bỏ
khoảng chờ đó:

| Trạng thái | Điều kiện | Hành vi |
|---|---|---|
| Đóng (bình thường) | FDW chưa lỗi, hoặc đã hết thời gian chờ | Query `global` qua FDW |
| Mở | FDW vừa lỗi, chưa qua `REPORT_FDW_RETRY_SECONDS` (mặc định 15 s) | Bỏ qua FDW, trả ngay dữ liệu CT kèm `X-Missing-Branches: HCM` |
| Nửa mở | Hết thời gian chờ | Request kế tiếp thử FDW lại. Thành công thì đóng, lỗi thì mở thêm một chu kỳ. |

- Trạng thái lưu trong bộ nhớ của tiến trình API (một worker uvicorn), mất khi khởi động lại API.
  Như vậy là đủ, vì sau khi khởi động lại, lần thử đầu tiên sẽ tự phát hiện B còn chết hay không.
- Khi B lên lại, báo cáo đủ trở lại sau tối đa `REPORT_FDW_RETRY_SECONDS` giây.
- Cấu hình mới trong `.env`: `REPORT_FDW_RETRY_SECONDS` (1 đến 3600 giây).

## Việc nên làm tiếp (chưa làm)

- **Đo hiệu năng:** chạy `db.py report local|global ... --explain` qua Tailscale, kết hợp độ trễ
  `preflight.py` in ra, để có số liệu "truy vấn cục bộ và truy vấn phân tán" cho báo cáo.

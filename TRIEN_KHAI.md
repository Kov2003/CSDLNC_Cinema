# Triển khai CinemaBooking trên 4 máy Windows qua Tailscale

Không dùng Docker. Mỗi máy cài thẳng phần mềm của mình, và các máy nói chuyện với nhau qua địa
chỉ Tailscale `100.x.y.z`.

## 1. Phân vai

| Máy | Người phụ trách | Chạy trên Windows | Chạy trong Ubuntu WSL | Cổng mở |
|---|---|---|---|---|
| **M1** | (host web) | PostgreSQL A (Cần Thơ), API, web | Redis Sentinel 1 | 5432, 8080 · WSL: 26379 |
| **M2** | | PostgreSQL B (TP. HCM) | — | 5432 |
| **M3** | | — | Redis Primary, Sentinel 2 | WSL: 6379, 26379 |
| **M4** | | — | Redis Replica, Sentinel 3 | WSL: 6379, 26379 |

Redis không có bản chính thức cho Windows, nên chạy trong Ubuntu WSL (Linux thật, không phải
container). Ubuntu WSL cài Tailscale riêng, nên **trên M1, M3, M4 có hai IP Tailscale**: một của
Windows, một của WSL. `.env` ghi đủ 5 IP: `M1_IP`, `M2_IP`, `M1_WSL_IP`, `M3_WSL_IP`, `M4_WSL_IP`.

Các nút liên kết với nhau như sau:

```
Trình duyệt ─► M1 web :8080 ─► API ─┬─► PostgreSQL A (M1) ──postgres_fdw──► PostgreSQL B (M2)
                                    ├─► PostgreSQL B (M2)   (đặt vé chi nhánh HCM, đồng bộ danh mục)
                                    └─► Sentinel 1/2/3 ─► Redis Primary (M3) ──replication──► Replica (M4)
```

## 2. Cài từ đầu bằng script (cách nên dùng)

Mỗi máy có một script trong thư mục `setup/`, tự cài mọi thứ còn thiếu:

| Máy | Script | Tự cài |
|---|---|---|
| M1 | `setup\M1.ps1` | PostgreSQL 16, Python 3.12, Node.js, Ubuntu WSL, Tailscale trong WSL, Sentinel 1, tạo `.env`, build API và web, tạo schema và dữ liệu trên A và B |
| M2 | `setup\M2.ps1` | PostgreSQL 16, cấu hình node B |
| M3 | `setup\M3.ps1` | Ubuntu WSL, Tailscale trong WSL, Redis Primary, Sentinel 2 |
| M4 | `setup\M4.ps1` | Ubuntu WSL, Tailscale trong WSL, Redis Replica, Sentinel 3 |

**Cách chạy:** mở PowerShell bằng **Run as Administrator**, vào thư mục repo, chạy
`powershell -ExecutionPolicy Bypass -File setup\M2.ps1` (đổi tên theo máy).

Script **dừng có chủ đích** ở những chỗ cần người làm, và in ra việc cần làm:
- khởi động lại máy sau khi cài WSL,
- mở Ubuntu lần đầu để tạo user,
- đăng nhập Tailscale trong Ubuntu,
- chờ file `.env`.

Làm xong thì **chạy lại đúng lệnh đó**. Bước nào xong rồi sẽ được bỏ qua. Lần đầu cài PostgreSQL,
script hỏi mật khẩu cho user `postgres`; hãy nhớ mật khẩu này vì các lần chạy sau sẽ hỏi lại.

### Thứ tự phối hợp

1. **Mỗi người** cài Tailscale cho Windows và đăng nhập (đã xong). Cài Git rồi lấy mã nguồn:
   `winget install Git.Git`, sau đó `git clone https://github.com/Kov2003/CSDLNC_Cinema.git`
   và `git switch <nhánh triển khai>`.
2. **M2, M3, M4** chạy script của mình. Script cài xong phần đầu thì dừng và in một dòng như
   `M2_IP=100.x.y.z` hoặc `M3_WSL_IP=100.x.y.z`. **Gửi dòng đó cho M1.**
3. **M1** chạy `setup\M1.ps1`. Khi tới bước `.env`, nhập 3 IP vừa nhận. Script tự sinh mọi mật khẩu.
4. **M1** mở thêm một cửa sổ Administrator và chạy `setup\share-env.ps1`. Script in ra lệnh cho
   các máy khác.
5. **M2, M3 (trước), M4 (sau)** chạy lại script của mình kèm IP M1, để tải `.env` và cài nốt:
   ```powershell
   powershell -ExecutionPolicy Bypass -File setup\M3.ps1 -EnvFrom <IP M1>
   ```
   Cả 3 máy tải xong thì **M1 bấm Ctrl+C** để ngừng chia sẻ (`.env` chứa mọi mật khẩu).
6. **M1** chạy lại `setup\M1.ps1`. Script kiểm tra 7 endpoint bằng `preflight.py`, rồi tạo schema,
   dữ liệu demo, lịch chiếu 30 ngày tới và FDW trên cả A và B.
7. **M1** chạy `setup\start-m1.ps1`. Script mở 3 cửa sổ: log Ubuntu (giữ Sentinel 1 chạy), API, web.

Không dùng Taildrop (`tailscale file cp`) để gửi `.env`: Taildrop chỉ gửi được giữa các thiết bị
cùng một tài khoản Tailscale, còn mỗi thành viên dùng tài khoản riêng.

### Ngày demo

| Máy | Việc cần làm |
|---|---|
| M2 | Bật máy. PostgreSQL tự chạy cùng Windows. |
| M3, M4 | Chạy `setup\watch-redis.ps1` và **để cửa sổ mở**. Lệnh này khởi động Ubuntu (Redis tự chạy) và hiện log. |
| M1 | Chạy `setup\start-m1.ps1` |

Các mục 3 đến 6 dưới đây mô tả từng bước mà script làm, để tự làm bằng tay hoặc gỡ lỗi khi script
báo lỗi.

## 3. Ubuntu WSL và Tailscale trong WSL (M1, M3, M4)

PowerShell chạy với quyền Administrator:

```powershell
wsl --install -d Ubuntu-24.04      # khởi động lại máy nếu được hỏi, rồi tạo user Ubuntu
```

Trong cửa sổ Ubuntu:

```sh
systemctl is-system-running        # phải in "running" hoặc "degraded"
```

Nếu lệnh trên báo lỗi, thêm hai dòng `[boot]` và `systemd=true` vào `/etc/wsl.conf`
(`sudo nano /etc/wsl.conf`), chạy `wsl --shutdown` trong PowerShell rồi mở lại Ubuntu.

```sh
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname=m3-redis    # m1-sentinel / m3-redis / m4-redis; mở link để đăng nhập
tailscale ip -4                          # đây là IP WSL, gửi cho người giữ .env
```

Đăng nhập bằng đúng tài khoản đã được mời vào tailnet.

## 4. PostgreSQL (M1 và M2)

1. Cài **PostgreSQL 16** bằng bộ cài EDB cho Windows: cổng 5432, không cần Stack Builder.
   **Nhớ mật khẩu user `postgres`** đặt lúc cài.
2. Chép `.env` vào thư mục gốc repo.
3. Mở PowerShell **Run as Administrator** tại thư mục repo:
   ```powershell
   powershell -ExecutionPolicy Bypass -File infra\postgres\setup-node.ps1 -Node B   # M1 dùng -Node A
   ```
   Script hỏi mật khẩu `postgres`, rồi:
   - tạo `cinema_admin` và database UTF8 (`cinema_hcm` trên B, `cinema_can_tho` trên A),
   - cho phép kết nối từ dải Tailscale `100.64.0.0/10` (mật khẩu bắt buộc, scram-sha-256),
   - khởi động lại PostgreSQL và mở cổng 5432 trên Windows Firewall, chỉ cho Tailscale.

   Script chạy lại nhiều lần vẫn an toàn.
4. Từ máy khác, kiểm tra: `Test-NetConnection <IP M2> -Port 5432` phải ra `TcpTestSucceeded : True`.

**M2 làm xong mục này là đủ.** Bảng, dữ liệu, login riêng và FDW đều do M1 tạo từ xa ở mục 6.
Dịch vụ `postgresql-x64-16` tự chạy khi bật máy, chỉ cần giữ máy bật và Tailscale kết nối.

## 5. Redis (M3, M4) và Sentinel 1 (M1)

Trong Ubuntu WSL, vào thư mục repo qua `/mnt` (ví dụ ổ D: là `/mnt/d/...`):

```sh
cd /mnt/d/duong/dan/toi/cinema
sudo sh infra/redis/install-node.sh M3      # M4 trên máy 4, M1 trên máy 1
```

Script sẽ:
- cài `redis-server` 7 từ Ubuntu,
- đọc `.env` (tự bỏ ký tự CRLF của Windows),
- tạo dịch vụ systemd `cinema-redis` (M3, M4) và `cinema-sentinel` (cả 3 máy),
- cảnh báo nếu IP trong `.env` khác IP Tailscale của WSL.

Chạy lại script sẽ áp dụng `.env` mới. Thêm `--reset` để xóa vai trò và trạng thái failover đã lưu
(chỉ dùng khi đổi IP hoặc mật khẩu).

**Giữ một cửa sổ Ubuntu mở** suốt thời gian chạy, vì WSL tự tắt khi không còn cửa sổ nào. Lệnh xem
log rất hợp để để sẵn trong lúc demo:

```sh
journalctl -f -u cinema-redis -u cinema-sentinel
```

## 6. M1: kiểm tra, khởi tạo dữ liệu, chạy API và web

Cài Python 3.12, Node.js 24 (`corepack enable` để có pnpm).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt

# Kiểm tra cả 7 endpoint. Mọi dòng phải là OK.
.\.venv\Scripts\python scripts\preflight.py

# Khởi tạo dữ liệu trên A và B (chạy lại được nhiều lần)
.\.venv\Scripts\python scripts\db.py migrate
.\.venv\Scripts\python scripts\db.py seed
.\.venv\Scripts\python -m scripts.programme --start 2026-12-06 --end 2026-12-31
.\.venv\Scripts\python scripts\db.py configure-fdw
.\.venv\Scripts\python scripts\db.py seed-demo-auth
.\.venv\Scripts\python scripts\db.py report global revenue

# Mở cổng web cho các thành viên khác (chạy một lần, quyền Administrator)
New-NetFirewallRule -DisplayName "CinemaBooking Web" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8080 -RemoteAddress 100.64.0.0/10
```

Chạy hai tiến trình, mỗi tiến trình một cửa sổ:

```powershell
# Cửa sổ 1: API
.\.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --root-path /api

# Cửa sổ 2: web (build một lần, sau đó chỉ cần "pnpm serve")
cd frontend; pnpm install; pnpm build; pnpm serve
```

Mọi thành viên mở `http://<IP M1>:8080`. Trang Dashboard hiển thị trạng thái 4 nút qua `/api/health/nodes`.

Máy khác không có venv vẫn kiểm tra được cổng bằng `python scripts/preflight.py --tcp`.

## 7. Thứ tự bật máy trong buổi demo

M2 và M1 (PostgreSQL tự chạy) → M3 rồi M4 (`setup\watch-redis.ps1`) → M1 (`setup\start-m1.ps1`,
script này mở luôn Ubuntu cho Sentinel 1). Tắt chế độ ngủ trên cả 4 máy:
`powercfg /change standby-timeout-ac 0`.

## 8. Kịch bản minh họa lỗi nút

| Thao tác | Máy | Kết quả mong đợi |
|---|---|---|
| `sudo systemctl stop cinema-redis` | M3 | Sau khoảng 5 s, Sentinel nâng M4 lên Primary. Giữ ghế vẫn chạy, health báo `redis-primary` đang ở M4. |
| `sudo systemctl start cinema-redis` | M3 | M3 quay lại làm replica của M4. |
| `Stop-Service postgresql-x64-16` (Administrator) | M2 | Chi nhánh CT vẫn đặt vé. HCM trả 503 `POSTGRES_UNAVAILABLE`. Dashboard và "Vé của tôi" (phạm vi toàn hệ thống) vẫn hiện số liệu CT, kèm cảnh báo vàng "Thiếu dữ liệu chi nhánh TP. Hồ Chí Minh". Lần đầu phải chờ khoảng 4 s cho FDW hết thời gian chờ. Trong 15 s tiếp theo (`REPORT_FDW_RETRY_SECONDS`), báo cáo trả ngay, không chờ nữa (circuit breaker). Đối chiếu: `db.py report global revenue` trên M1 vẫn lỗi, vì gọi FDW trực tiếp, không có xử lý lỗi nút. |
| `Start-Service postgresql-x64-16` | M2 | API tự kết nối lại, không cần khởi động lại. Phần trạng thái node trên Dashboard tự làm mới mỗi 20 s. Báo cáo doanh thu thì tải lại trang: sau tối đa 15 s (hết thời gian chờ của circuit breaker), báo cáo hiện đủ CT và HCM, hết cảnh báo. |
| `tailscale down` (PowerShell) | M2 | Giống như rút dây mạng của B. `tailscale up` để nối lại. |
| `wsl -d Ubuntu-24.04 -u root --exec tailscale down` | M4 | Giống như rút dây mạng của Redis Replica (Tailscale của Redis nằm trong Ubuntu, không phải Windows). |

## 9. Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Script báo `winget was not found` | Cài "App Installer" từ Microsoft Store rồi chạy lại. |
| winget không cài được PostgreSQL | Tự cài PostgreSQL 16 từ trang EDB (cổng 5432, bỏ Stack Builder), rồi chạy lại script: script nhận ra bản đã cài. |
| Quên mật khẩu user `postgres` | Gỡ PostgreSQL 16, xóa thư mục `C:\Program Files\PostgreSQL\16`, chạy lại script. Trên M1 thì phải chạy lại cả bước tạo dữ liệu (script tự làm). |
| `Could not download .env` | M1 chưa chạy `setup\share-env.ps1`, đã bấm Ctrl+C, hoặc nhập sai IP M1 (dùng IP Windows của M1). |
| `preflight` báo FAIL ở Redis/Sentinel dù M3, M4 đã cài xong | Cửa sổ log trên máy đó đã bị đóng nên Ubuntu tắt. Chạy lại `setup\watch-redis.ps1` và để cửa sổ mở. |
| `preflight` báo `timed out` | Máy đích tắt Tailscale, sai IP trong `.env`, hoặc chưa mở firewall (chạy lại `setup-node.ps1`). |
| `no pg_hba.conf entry` | Chạy lại `setup-node.ps1` trên máy PostgreSQL đó. |
| `password authentication failed` | `.env` giữa các máy không giống nhau. Gửi lại cùng một file và chạy lại script cài đặt. |
| Redis/Sentinel `FAILED` | `journalctl -u cinema-redis -n 50` trong Ubuntu. Hay gặp nhất: thiếu mật khẩu trong `.env`. |
| Redis chập chờn, failover tự xảy ra | `tailscale status` cho thấy kết nối đi qua `relay`. Tăng `REDIS_SENTINEL_DOWN_AFTER_MS` lên 10000, chạy lại `install-node.sh ... --reset`. |
| Không vào được web từ máy khác | Thiếu firewall rule cổng 8080 trên M1, hoặc `pnpm serve` chưa chạy. |

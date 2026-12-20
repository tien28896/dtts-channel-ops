# Channel Ops — Bộ công cụ phụ trợ cho Đối Thoại Thời Sự 24H

Thư mục này hoạt động **độc lập** với `D:\Channel_DTTS\Auto Video` (không sửa hay ghi đè `input/`, `workspace/`, `output/` của Auto Video).

## 3 module chính

1. **`1_outlier_finder.py` — Quét đối thủ & tìm video Outlier (không cần API key)**
   - Dùng `yt-dlp` đọc danh sách video dài của các kênh đối thủ trong `config.json` (tự loại bỏ Shorts theo thời lượng `min_duration_seconds`).
   - Tính trung vị (median) lượt xem từng kênh và đánh dấu video có `views / median >= outlier_multiplier`.
   - Xuất báo cáo `.md` và `.csv` vào `reports/`.
   - Chạy nhanh: double-click `chay_outlier.bat`.

2. **`2_news_radar.py` — Gom tin nóng RSS & lọc theo từ khóa (kiểu TrendRadar gọn nhẹ)**
   - Đọc các nguồn RSS báo chí Việt Nam (VnExpress, Tuổi Trẻ, Thanh Niên, Dân Trí...).
   - Chấm điểm theo nhóm từ khóa (`BĐS & Kinh tế`, `AI & Công nghệ`, `Chính sách & Đời sống`), chống trùng lặp qua `data/seen_news.json`.
   - Xuất bản tin Markdown vào `reports/` và tùy chọn gửi thông báo qua **Telegram Bot** hoặc **Discord Webhook** (bật trong `config.json`).
   - Chạy nhanh: double-click `chay_news_radar.bat`.

3. **`3_youtube_uploader.py` — Upload Unlisted / Hẹn giờ từ Auto Video**
   - Tự động đọc `D:\Channel_DTTS\Auto Video\workspace\youtube_metadata.json`, file video `.mp4` mới nhất và thumbnail mới nhất trong `output/` (có thể chỉ định tay bằng `--video`, `--thumb`, `--meta`).
   - Mặc định chạy chế độ **`--dry-run`** (chỉ kiểm tra & in xem trước, không upload).
   - Khi muốn upload thật: thêm `--upload` (mặc định `unlisted` để bạn duyệt lại trước khi công khai). Có thể hẹn giờ bằng `--publish-at "2026-12-20T19:00:00+07:00"`.
   - Thiết lập OAuth2 lần đầu:
     1. Vào Google Cloud Console → bật **YouTube Data API v3**.
     2. Tạo **OAuth 2.0 Client ID** (loại **Desktop app**) → tải file JSON lưu vào `credentials\client_secret.json`.
     3. Chạy `chay_upload_dryrun.bat` để kiểm tra, sau đó chạy lệnh `--upload` lần đầu sẽ mở trình duyệt đăng nhập 1 lần để lưu `credentials\token.json`.

## Lưu ý quota YouTube API
- Quota mặc định của Google là **10.000 units/ngày**.
- Mỗi lần upload video tốn **1.600 units** (đủ cho ~6 video/ngày).

## Xem trên điện thoại 24/7 (tắt PC vẫn tự cập nhật)
Thư mục này đã cấu hình sẵn **GitHub Actions + GitHub Pages + PWA** (`.github/workflows/channel_ops.yml`, `manifest.json`, `icon.svg`, `.gitignore`):
1. Tạo 1 repo mới trên GitHub (ví dụ `dtts-channel-ops`). *(`.gitignore` đã chặn sẵn `credentials/` và `.venv/`.)*
2. Đẩy toàn bộ thư mục `D:\Channel_DTTS\Channel Ops` lên repo (branch `main`).
3. Trên GitHub → **Settings → Pages → Build and deployment → Source: `GitHub Actions`**.
4. Vào tab **Actions** → chọn **Channel Ops Auto Update & Pages** → bấm **Run workflow** lần đầu (sau đó tự chạy **7h, 12h, 18h giờ VN** mỗi ngày).
5. Mở link `https://<ten-github>.github.io/<ten-repo>/` trên điện thoại → bấm **Chia sẻ / Menu → Thêm vào màn hình chính** để dùng như app riêng.


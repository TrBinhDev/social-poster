# social-poster

Phần mềm cá nhân đăng bài lên **Instagram** và **Threads** qua API chính thức của Meta.
Hỗ trợ nhiều tài khoản; mỗi tài khoản Instagram / Threads độc lập, không cần gắn với nhau.

> Trạng thái: **giai đoạn 0**, mới có script dòng lệnh để kiểm API và thử đăng ảnh / bài chữ.
> Giao diện, hẹn giờ và video sẽ có ở các giai đoạn sau.

## Cấu trúc

| Đường dẫn | Nội dung |
|---|---|
| `poster/instagram.py` | Instagram API (đăng 1 ảnh, nhiều ảnh, token, giới hạn 24h) |
| `poster/threads.py` | Threads API (bài chữ, 1 ảnh, nhiều ảnh, token, giới hạn 24h) |
| `poster/media.py` | Đổi ảnh (PNG, HEIC...) sang JPEG, kiểm khung Instagram, giảm kích thước |
| `poster/tunnel.py` | Link công khai tạm thời cho ảnh trên máy (Cloudflare Quick Tunnel) |
| `poster/store.py` | SQLite local `data/poster.db`: tài khoản, token, lịch sử đăng |
| `poster/secret_box.py` | Mã hóa token bằng Windows DPAPI |
| `try_post.py` | Script dòng lệnh |

## Cài đặt trên máy

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
winget install --id Cloudflare.cloudflared
copy .env.example .env   # rồi điền app secret (xem bên dưới)
```

## Chuẩn bị trên Meta (làm 1 lần)

Tên các mục trong trang Meta có thể khác một chút theo thời điểm.

### 1. Tài khoản Instagram
Với **mỗi** nick Instagram muốn đăng: Cài đặt → Loại tài khoản và công cụ → **Chuyển sang tài khoản nhà sáng tạo**,
và để **công khai**. Threads không cần chuyển gì.

### 2. Tạo ứng dụng Meta
1. Vào <https://developers.facebook.com>, đăng nhập, đăng ký làm nhà phát triển nếu chưa có.
2. **Tạo ứng dụng** → chọn trường hợp sử dụng **Instagram API** (quản lý nội dung Instagram, đăng nhập bằng Instagram)
   và **Threads API**. Nếu không thêm được cả hai vào một ứng dụng thì tạo hai ứng dụng riêng, phần mềm vẫn dùng được.
3. Để ứng dụng ở **chế độ phát triển**, không cần nộp xét duyệt vì chỉ dùng cho nick của mình.

### 3. Instagram: thêm nick và lấy token
1. Instagram API → **API setup with Instagram business login**.
2. Chép **Instagram app secret** vào `.env` (`IG_APP_SECRET`).
3. Mục tạo access token → **Add account** → đăng nhập nick Instagram. Nếu Meta gửi lời mời thử nghiệm thì vào app
   Instagram của nick đó: Cài đặt → Quyền của ứng dụng và trang web → **Lời mời thử nghiệm** → chấp nhận.
4. Bấm **Generate token** cạnh nick, chép token và thêm vào phần mềm:
   ```powershell
   .venv\Scripts\python try_post.py add shop-ig --platform instagram
   ```
   Token được hỏi ở dạng ẩn, lưu vào SQLite và mã hóa; không dán token vào `.env` hay chat.

### 4. Threads: thêm nick và lấy token
1. Threads API → **Permissions**: bật `threads_basic` và `threads_content_publish`.
2. Threads API → **Settings**: chép **Threads app secret** vào `.env` (`THREADS_APP_SECRET`).
3. **App roles → Roles → Add people → Threads Tester**, nhập tên nick Threads.
4. Trên Threads của nick đó: Cài đặt → Tài khoản → **Quyền của trang web** → **Lời mời** → chấp nhận.
5. Tạo token cho nick (mục **User Token Generator** trong phần Threads API, hoặc Graph API Explorer chọn host
   `threads.net`) rồi thêm vào phần mềm:
   ```powershell
   .venv\Scripts\python try_post.py add shop-th --platform threads
   ```

Tên tài khoản tự đặt (chữ thường không dấu, số, `-`, `_`). Thêm bao nhiêu nick cũng được, mỗi nick một lần `add`.

## Dùng

```powershell
# Danh sách tài khoản và hạn token
.venv\Scripts\python try_post.py accounts

# Kiểm token + số bài đã đăng trong 24 giờ
.venv\Scripts\python try_post.py check --all

# Kiểm ảnh và nội dung, KHÔNG đăng
.venv\Scripts\python try_post.py post shop-ig shop-th --image ao.jpg --text "Áo len mới về" --dry-run

# Đăng thật: 1 ảnh, nhiều ảnh (lặp --image), hoặc chỉ chữ (Threads)
.venv\Scripts\python try_post.py post shop-ig shop-th --image ao1.jpg --image ao2.jpg --text-file caption.txt
.venv\Scripts\python try_post.py post shop-th --text "Hôm nay shop nghỉ"

# Gia hạn token (nên chạy trước khi hết 60 ngày), lịch sử, xóa tài khoản
.venv\Scripts\python try_post.py refresh --all
.venv\Scripts\python try_post.py history
.venv\Scripts\python try_post.py remove shop-th --yes
```

Mỗi tài khoản đăng độc lập: một nick lỗi thì các nick khác vẫn đăng.

## Giới hạn (theo tài liệu Meta)
- Instagram: 50 bài / 24 giờ mỗi nick; caption tối đa 2.200 ký tự, 30 hashtag; bài nhiều ảnh tối đa 10;
  ảnh JPEG, khung từ 4:5 (dọc) đến 1,91:1 (ngang).
- Threads: 250 bài / 24 giờ mỗi nick; chữ tối đa 500 ký tự; bài nhiều ảnh tối đa 20.
- Token dài hạn sống 60 ngày, gia hạn bằng `refresh`.

## Kiểm thử

```powershell
.venv\Scripts\python -m pytest -q
```

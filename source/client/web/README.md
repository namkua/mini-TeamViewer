# MODULE: WEB VIEWER (REACT CLIENT)

## Vai trò
Web Viewer là giao diện điều khiển trực tiếp trên trình duyệt, không yêu cầu người dùng cài đặt phần mềm:
1. **Hybrid Transport (`useRemoteTransport`):**
   - Tự động đàm phán kết nối **WebRTC P2P (UDP)** qua Signaling Server để truyền video mượt mà và gửi sự kiện chuột/phím qua DataChannel (`mouse` & `control`).
   - Tự động fallback (hoặc cho phép chuyển thủ công trên thanh `ControlHeader`) sang **WebSocket Relay (TCP)** nhận chuỗi byte nhị phân JPEG (`Blob`) và vẽ lên HTML5 Canvas.
2. **Remote Viewport (`<video>` & `<canvas>`):** Bắt sự kiện chuột (`mousemove`, `mousedown`, `mouseup`, `wheel`), bàn phím (`keydown`, `keyup`), chuẩn hóa tọa độ tương đối $0.0 \to 1.0$ để tương thích mọi độ phân giải máy Host.
3. **Adaptive Quality & Controls:** Thanh điều khiển cho phép chỉnh FPS (5–60), chất lượng JPEG (20%–95%), bật/tắt HUD, chế độ toàn màn hình và tự động kết nối lại khi rớt mạng.
4. **Network HUD Monitor:** Hiển thị trực quan theo thời gian thực:
   - **Giao thức:** `WebRTC P2P (UDP)` hoặc `WebSocket Relay (TCP)`.
   - **RTT (Ping):** Độ trễ vòng lặp (ms) qua `PING`/`PONG` hoặc WebRTC ICE stats.
   - **FPS & Bitrate / Băng thông:** Tốc độ khung hình và lưu lượng truyền tải (KB/s – MB/s).
   - **ICE & Codec:** Loại kết nối ICE (`host` / `srflx` / `relay`), Codec video (`VP8` / `H264`) và độ phân giải.

## Hướng dẫn chạy

### 1. Cài đặt thư viện
```bash
npm install
```

### 2. Khởi chạy ở môi trường phát triển (Dev)
```bash
npm run dev
# Truy cập trên máy chủ: http://localhost:3000
# Truy cập từ máy khác cùng mạng Wi-Fi/LAN: http://<IP-LAN-MAY-CHU>:3000
```
*Lưu ý: `ConnectModal` tự động lấy `window.location.hostname` để trỏ API/WebSocket về cổng `8000` của máy chủ khi truy cập qua mạng LAN.*

### 3. Build chạy bằng Docker
```bash
docker build -t remote-desktop-web .
docker run -p 3000:80 remote-desktop-web
```

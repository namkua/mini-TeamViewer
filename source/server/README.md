# MODULE: RELAY SERVER (FastAPI)

## Vai trò
Máy chủ trung chuyển & báo hiệu (Hybrid Relay & Signaling Server) đóng vai trò trung tâm điều phối kết nối:
1. **REST API (`/api/v1`):**
   - `GET /api/v1/health`: Kiểm tra tình trạng server và số phòng đang hoạt động.
   - `POST /api/v1/devices/register`: Cấp phát/đăng ký Device ID 6 số, lưu mã PIN và thông tin thiết bị vào SQLite.
   - `POST /api/v1/session/verify`: Xác thực Device ID và PIN trước khi mở WebSocket.
   - `GET /api/v1/devices/{device_id}`: Kiểm tra trạng thái trực tuyến và độ phân giải của thiết bị.
2. **WebSocket Relay & WebRTC Signaling (`/ws`):**
   - **Host (`/ws/host/{device_id}?pin=...`):** Nhận luồng nhị phân JPEG khi có Viewer ở chế độ WebSocket Relay, đồng thời nhận/chuyển tiếp các gói Signaling WebRTC (`WEBRTC_ANSWER`, `WEBRTC_ICE`, `CAPABILITIES`) đến đúng `viewer_id`.
   - **Viewer (`/ws/viewer/{device_id}?pin=...`):** Cấp phát `viewer_id` (UUID) cho mỗi trình duyệt kết nối, chuyển tiếp gói Signaling (`WEBRTC_OFFER`, `WEBRTC_ICE`, `SWITCH_TRANSPORT`, `VIEWER_JOINED`) và gói điều khiển JSON về Host Agent.
   - Áp dụng timeout gửi frame cho từng Viewer và xử lý ngắt kết nối `websocket.disconnect` an toàn để tránh treo luồng Host.

## Hướng dẫn chạy

### Cách 1: Chạy trực tiếp với Python
```bash
# Tạo môi trường ảo
python3 -m venv venv
source venv/bin/activate # Hoặc venv\Scripts\activate trên Windows

# Cài đặt thư viện
pip install -r requirements.txt

# Khởi chạy server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
API Documentation tự động tại: `http://localhost:8000/docs`

### Cách 2: Chạy bằng Docker
```bash
docker build -t remote-desktop-server .
docker run -p 8000:8000 remote-desktop-server
```

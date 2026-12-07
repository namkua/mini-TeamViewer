# MODULE: HOST AGENT (DESKTOP CLIENT)

## Vai trò
Host Agent là chương trình chạy trên máy tính cần chia sẻ màn hình và cho phép điều khiển từ xa:
1. **Chụp màn hình (`screen_capture.py`):** Sử dụng thư viện `mss` chụp desktop tốc độ cao và `Pillow` resize/nén JPEG trong RAM.
2. **Truyền tải Hybrid (`agent.py` & `webrtc_peer.py`):**
   - **WebRTC P2P (Mặc định khi có `aiortc` & `av`):** Đẩy khung hình qua `ScreenVideoTrack` (VP8/H.264) và nhận lệnh điều khiển qua 2 DataChannel (`mouse`, `control`).
   - **WebSocket Relay (Fallback):** Gửi luồng byte JPEG nhị phân lên Relay Server khi có Viewer sử dụng chế độ WebSocket hoặc khi WebRTC bị chặn/tắt bằng `--no-webrtc`.
3. **Điều khiển & Local Input Priority (`input_handler.py`):**
   - Lắng nghe gói tin JSON (`MOUSE_MOVE`, `MOUSE_CLICK`, `MOUSE_SCROLL`, `KEY_EVENT`) và thực thi bằng `pynput`.
   - Hỗ trợ ưu tiên người ngồi máy thật (khóa điều khiển từ xa 2.0s khi có thao tác vật lý). Trên Windows, sử dụng `win32_event_filter` kiểm tra cờ `LLKHF_INJECTED` / `LLMHF_INJECTED` từ hệ điều hành để phân biệt chính xác thao tác thật và phím/chuột gõ nhanh từ xa.
4. **Giao diện Tkinter (`gui.py`):** Hiển thị Device ID 6 số, mã PIN ngẫu nhiên, nút sao chép, nút đổi PIN và trạng thái kết nối (sử dụng hàng đợi `queue.Queue` an toàn đa luồng khi thu nhỏ cửa sổ).

## Hướng dẫn chạy

### 1. Cài đặt môi trường
```bash
python3 -m venv venv
source venv/bin/activate # Hoặc venv\Scripts\activate trên Windows
pip install -r requirements.txt
```
*(Nếu không cần WebRTC P2P hoặc gặp lỗi biên dịch `av`/`aiortc`, Agent vẫn chạy bình thường ở chế độ WebSocket Relay với `websockets`, `mss`, `pillow`, `pynput`, `requests`.)*

### 2. Khởi chạy
```bash
# Chạy với cấu hình mặc định trong config.py (tự sinh Device ID & mã PIN ngẫu nhiên 6 số)
python agent.py

# Chỉ định rõ Server (VD: cùng mạng Wi-Fi/LAN hoặc localhost) và mã PIN riêng
python agent.py --server http://192.168.1.15:8000 --ws ws://192.168.1.15:8000 --pin 654321

# Chạy chế độ terminal không bật giao diện đồ họa
python agent.py --no-gui

# Chỉ dùng WebSocket Relay (tắt WebRTC P2P)
python agent.py --no-webrtc

# Chạy chế độ Mock Screen (cho máy không có màn hình thật hoặc Docker)
python agent.py --mock
```

### 3. Đóng gói thành file chạy duy nhất (.exe trên Windows)
```bash
pip install pyinstaller
pyinstaller --onefile --noconsole agent.py
# File chạy sau khi đóng gói sẽ nằm tại: dist/agent.exe
```

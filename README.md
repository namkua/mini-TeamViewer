# BÀI TẬP LỚN: LẬP TRÌNH MẠNG (PTIT)

## ĐỀ TÀI: HỆ THỐNG ĐIỀU KHIỂN MÁY TÍNH TỪ XA QUA GIAO DIỆN WEB (WEB-BASED REMOTE DESKTOP / MINI ANYDESK)

> **Học viện Công nghệ Bưu chính Viễn thông — Khoa Công nghệ Thông tin 1**  
> **Giảng viên phụ trách:** TS. Đặng Ngọc Hùng  

---

## THÔNG TIN NHÓM

| STT | Họ và Tên | MSSV | Nhiệm vụ phụ trách |
| :---: | :--- | :---: | :--- |
| 1 | Nguyễn Công Hải Nam | B23DCCN583 | Phụ trách phần Server (Relay Server, WebSocket Router, REST API, Database) |
| 2 | Nguyễn Hoàng Tùng | B23DCCN901 | Phụ trách phần Client (Host Agent Python & Web Viewer React) |

**Tên nhóm:** Nhóm 22 — Lập trình mạng  
**Chủ đề đã đăng ký:** Hệ thống điều khiển máy tính từ xa qua WebSocket & WebRTC (Web-based Remote Desktop)

---

## MÔ TẢ HỆ THỐNG

Dự án hiện thực hóa giải pháp **Remote Desktop gọn nhẹ** kết hợp giữa ứng dụng Web và Desktop Native theo kiến trúc **Hybrid Transport (WebRTC P2P + WebSocket Relay Fallback)**:
- **Người điều khiển (Viewer):** Không cần cài đặt bất kỳ phần mềm nào, chỉ cần mở trình duyệt Web (Chrome, Edge, Safari...) trên laptop, máy tính bảng hoặc điện thoại là có thể theo dõi màn hình và điều khiển chuột, bàn phím máy tính từ xa theo thời gian thực.
- **Máy bị điều khiển (Host):** Chạy ứng dụng **Desktop Agent** bằng Python (có giao diện Tkinter hiển thị ID/PIN hoặc chạy `--no-gui`). Ứng dụng tự động đăng ký với máy chủ, nhận **Device ID (6 chữ số)** và sinh **mã PIN 6 chữ số ngẫu nhiên**.
- **Máy chủ chuyển tiếp & báo hiệu (Hybrid Relay & Signaling Server):** Xây dựng trên nền tảng **FastAPI**, quản lý các phòng phiên làm việc (Session Rooms) và hỗ trợ song song 2 cơ chế truyền tải:
  - **WebRTC P2P (UDP — Ưu tiên mặc định):** Server làm Signaling trao đổi SDP Offer/Answer và ICE Candidates (`stun:stun.l.google.com:19302`) 1-1 theo `viewer_id`. Video màn hình (VP8/H.264) và lệnh điều khiển qua DataChannel (`mouse`, `control`) đi trực tiếp giữa Host và Viewer với độ trễ cực thấp.
  - **WebSocket Relay (TCP — Fallback tự động / chuyển tay):**
    - **Luồng Downlink (Hình ảnh):** Dãy byte nhị phân thô (`Binary Frame`) của ảnh JPEG được chuyển tiếp từ Host đến Viewer qua Server.
    - **Luồng Uplink (Điều khiển):** Gói tin JSON (`Text Frame`) chứa sự kiện chuột/phím từ Viewer gửi về Host.

### Cấu trúc logic tổng quát:
```
[Máy bị điều khiển: Python Agent] ◄════════ WebRTC P2P (UDP: Video + DataChannels) ════════► [Người điều khiển: React Web App]
          ▲                                                                                                ▲
          │ 1. Signaling (Offer/Answer/ICE) & Capabilities                                                 │ (Port 3000)
          │ 2. Fallback: Binary JPEG Frames + JSON Control                                                 │
          ▼                                                                                                ▼
          └──────────────────────► [Máy chủ trung chuyển: FastAPI Server] (Port 8000) ◄────────────────────┘
```

---

## CÔNG NGHỆ SỬ DỤNG

| Thành phần | Công nghệ / Thư viện | Vai trò kỹ thuật |
| :--- | :--- | :--- |
| **Relay & Signaling Server** | Python 3.11 + **FastAPI** | Server WebSocket bất đồng bộ (`asyncio`), định tuyến Signaling 1-1 & chuyển tiếp gói tin |
| | Uvicorn (ASGI) | Máy chủ Web Server hiệu năng cao |
| | SQLAlchemy + SQLite (`aiosqlite`) | Quản lý thiết bị, kiểm tra PIN bảo mật, trạng thái trực tuyến |
| **Host Agent** | Python 3.10+ | Chạy trên máy bị điều khiển (GUI `tkinter` hoặc `--no-gui`) |
| | `aiortc` + `av` (PyAV) | Thiết lập WebRTC `RTCPeerConnection`, encode video VP8/H.264 & DataChannels (`mouse`, `control`) |
| | `mss` | Thư viện chụp màn hình tốc độ cao (~60 FPS) |
| | `Pillow` (PIL) | Resize và nén ảnh màn hình thành chuỗi byte JPEG trong RAM (chế độ WebSocket Fallback) |
| | `pynput` | Điều khiển chuột/phím tầng OS & lắng nghe thao tác vật lý (Local Input Priority) |
| | `websockets` | Socket client bất đồng bộ kết nối liên tục với Server (Signaling & Relay) |
| **Web Viewer** | **React 18 + Vite** | Giao diện điều khiển SPA (Single Page Application) |
| | WebRTC API + HTML5 `<video>` / `<canvas>` | Render video P2P hoặc luồng byte ảnh nhị phân JPEG |
| | Lucide React | Hệ thống icon giao diện người dùng |
| **Triển khai** | **Docker & Docker Compose** | Đóng gói toàn bộ Server và Web Viewer chạy độc lập chỉ với 1 câu lệnh |

---

## HƯỚNG DẪN CHẠY DỰ ÁN

### Cách 1: Khởi chạy nhanh bằng Docker (Khuyên dùng)
Yêu cầu: Đã cài đặt Docker và Docker Compose.

```bash
# 1. Khởi động Relay/Signaling Server và Web Viewer bằng Docker
docker-compose up --build
```
- Máy chủ Server sẽ chạy tại: `http://localhost:8000` (Tài liệu API: `http://localhost:8000/docs`)
- Giao diện Web Viewer sẽ chạy tại: `http://localhost:3000` (trên máy khác cùng mạng Wi-Fi/LAN truy cập `http://<IP-LAN-MAY-CHU>:3000`)

```bash
# 2. Khởi chạy Host Agent trên máy cần điều khiển:
cd source/client/agent
pip install -r requirements.txt
python agent.py --server http://<IP-LAN-MAY-CHU>:8000 --ws ws://<IP-LAN-MAY-CHU>:8000
```
*Lưu ý: Cửa sổ giao diện (hoặc console khi chạy `--no-gui`) của Agent sẽ hiển thị mã **Device ID** (6 chữ số) và **mã PIN** ngẫu nhiên 6 chữ số. Trên trình duyệt máy điều khiển, mở `http://localhost:3000` (hoặc `http://<IP-LAN-MAY-CHU>:3000`) và nhập ID/PIN để bắt đầu điều khiển.*

---

### Cách 2: Chạy trực tiếp (Local không dùng Docker)

#### Bước 1: Chạy Relay Server (FastAPI)
```bash
cd source/server
python3 -m venv venv
source venv/bin/activate # Hoặc venv\Scripts\activate trên Windows
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

#### Bước 2: Chạy Web Viewer (React)
```bash
cd source/client/web
npm install
npm run dev
# Mở trình duyệt tại: http://localhost:3000 (hoặc http://<IP-LAN>:3000 trong cùng Wi-Fi)
```

#### Bước 3: Chạy Host Agent (Python)
```bash
cd source/client/agent
python3 -m venv venv
source venv/bin/activate # Hoặc venv\Scripts\activate trên Windows
pip install -r requirements.txt
python agent.py
# Có thể truyền thêm --server / --ws / --pin / --no-gui / --no-webrtc / --mock
```

---

## GIAO TIẾP (GIAO THỨC SỬ DỤNG)

### 1. Bảng API REST (Khởi tạo & Xác thực phiên)

| Endpoint | Protocol | Method | Input (JSON) | Output (JSON) | Mục đích |
| :--- | :---: | :---: | :--- | :--- | :--- |
| `/api/v1/health` | HTTP/1.1 | `GET` | — | `{"status": "online", "active_rooms": 1}` | Kiểm tra tình trạng server |
| `/api/v1/devices/register` | HTTP/1.1 | `POST` | `{"name":"PC-Nam", "pin":"123456"}` | `{"status":"ok", "device_id":"839201", "pin":"123456"}` | Agent đăng ký lấy mã 6 số |
| `/api/v1/session/verify` | HTTP/1.1 | `POST` | `{"device_id":"839201", "pin":"123456"}` | `{"valid":true, "is_online":true, "screen_resolution":"1920x1080"}` | Web kiểm tra mã trước khi nối |
| `/api/v1/devices/{id}` | HTTP/1.1 | `GET` | — | `{"device_id":"839201", "name":"PC-Nam", "is_online":true}` | Kiểm tra trạng thái máy |

---

### 2. Giao thức WebSocket & WebRTC Channels

| Endpoint WebSocket | Chiều dữ liệu | Định dạng gói tin | Nội dung chi tiết |
| :--- | :---: | :---: | :--- |
| `ws://<server>/ws/host/{id}?pin=...` | Host ➔ Server | **Binary Frame** | Dãy byte thô nén JPEG của màn hình (khi có Viewer ở chế độ WebSocket) |
| | Host ⇄ Server | **Text (JSON)** | Signaling (`CAPABILITIES`, `WEBRTC_ANSWER`, `WEBRTC_ICE`), `PONG`, `LOCAL_INPUT_ACTIVE`, nhận điều khiển & `VIEWER_STATUS` |
| `ws://<server>/ws/viewer/{id}?pin=...` | Server ➔ Web | **Binary Frame** | Chuyển tiếp mảng byte JPEG để render lên Canvas (chế độ WebSocket Fallback) |
| | Web ⇄ Server | **Text (JSON)** | `VIEWER_IDENTITY`, `HOST_STATUS`, Signaling (`WEBRTC_OFFER`, `WEBRTC_ICE`, `SWITCH_TRANSPORT`), điều khiển chuột/phím, `PING` |

#### Các định dạng gói tin JSON điều khiển & Signaling:
- **Chuột di chuyển (Normalized coordinates):**
  `{"type": "MOUSE_MOVE", "x_ratio": 0.542, "y_ratio": 0.312}`
- **Nhấn / Cuộn chuột:**
  `{"type": "MOUSE_CLICK", "button": "left", "action": "down"}`  
  `{"type": "MOUSE_SCROLL", "dx": 0, "dy": -120}`
- **Bàn phím:**
  `{"type": "KEY_EVENT", "key": "Enter", "action": "down"}`
- **Cấu hình chất lượng & Chuyển giao thức:**
  `{"type": "CONFIG_UPDATE", "fps": 30, "quality": 60, "scale": null}`  
  `{"type": "SWITCH_TRANSPORT", "mode": "webrtc"}` *(hoặc `"websocket"`)*
- **Signaling WebRTC (định tuyến 1-1 qua `viewer_id`):**
  `WEBRTC_OFFER`, `WEBRTC_ANSWER`, `WEBRTC_ICE`, `CAPABILITIES`
- **Ưu tiên người ngồi máy thật (Local Input Priority):**
  `{"type": "LOCAL_INPUT_ACTIVE", "message": "Người ngồi máy thật đang thao tác. Tạm khóa điều khiển từ xa.", "timeout": 2.0}`
- **Đo Ping RTT (Heartbeat):**
  - Web gửi: `{"type": "PING", "timestamp": 1718000000000}`
  - Agent phản hồi: `{"type": "PONG", "timestamp": 1718000000000}`
  - Web tính: $\text{Ping} = \text{Date.now()} - \text{timestamp}$ (hoặc lấy `currentRoundTripTime` từ `RTCPeerConnection.getStats()` khi chạy WebRTC).

---

## CẤU TRÚC DỰ ÁN

```
WebTeamViewer/
├── INSTRUCTION.md               # Hướng dẫn của Giảng viên (Không chỉnh sửa)
├── README.md                    # Tài liệu mô tả dự án và hướng dẫn chạy
├── PROJECT_SPECIFICATION.md     # Tài liệu đặc tả kỹ thuật chi tiết
├── docker-compose.yml           # Khởi chạy Server & Web Viewer bằng 1 lệnh
├── statics/                     # Thư mục chứa tài nguyên tĩnh
└── source/
    ├── server/                  # Module máy chủ Relay & Signaling (FastAPI)
    │   ├── app/
    │   │   ├── main.py          # Entrypoint FastAPI app, CORS, lifespan
    │   │   ├── config.py        # Cấu hình biến môi trường, port, database URL
    │   │   ├── database.py      # Kết nối SQLite bất đồng bộ (SQLAlchemy)
    │   │   ├── models.py        # Model ORM bảng Device lưu trạng thái thiết bị
    │   │   ├── schemas/         # Pydantic schemas kiểm thực dữ liệu
    │   │   ├── services/        # Logic đăng ký thiết bị và xác thực PIN
    │   │   ├── ws/              # Logic ConnectionManager (1-1 viewer_id) & WebSocket Router
    │   │   └── api/             # REST API Router
    │   ├── requirements.txt
    │   ├── Dockerfile
    │   └── README.md
    └── client/
        ├── README.md
        ├── agent/               # Module Desktop Agent (Python)
        │   ├── agent.py         # Điều phối luồng WebRTC/WebSocket, đăng ký thiết bị
        │   ├── webrtc_peer.py   # Quản lý RTCPeerConnection, ScreenVideoTrack, DataChannels
        │   ├── screen_capture.py# Chụp màn hình (mss) và nén JPEG/RGB (Pillow)
        │   ├── input_handler.py # Điều khiển chuột/phím (pynput) & Local Input Priority
        │   ├── gui.py           # Giao diện Tkinter an toàn đa luồng (hiển thị ID/PIN)
        │   ├── config.py        # Cấu hình mặc định, DPI Awareness & Retina factor
        │   ├── requirements.txt
        │   └── README.md
        └── web/                 # Module Web Viewer (React + Vite)
            ├── src/
            │   ├── hooks/
            │   │   └── useRemoteTransport.js # Quản lý Hybrid WebRTC + WebSocket & reconnect
            │   ├── components/  # RemoteViewport, ControlHeader, NetworkHUD, ConnectModal
            │   ├── utils/       # protocol.js, webrtcStats.js
            │   ├── App.jsx      # Giao diện chính kết nối hook và components
            │   └── main.jsx
            ├── package.json
            ├── vite.config.js
            ├── Dockerfile
            └── README.md
```

---

## HƯỚNG PHÁT TRIỂN TIẾP THEO

Nhằm nâng cấp hệ thống lên giải pháp điều khiển máy tính từ xa hoàn chỉnh hơn nữa (tương đương TeamViewer, AnyDesk), dự án có thể mở rộng theo các hướng sau:

1. **Tối ưu phần cứng cho WebRTC & Bổ sung TURN Server:**
   - Hỗ trợ mã hóa phần cứng GPU (Nvidia NVENC, Intel QuickSync, Apple VideoToolbox) để giảm tải CPU khi stream ở 60 FPS độ phân giải cao.
   - Triển khai thêm **TURN Server (Coturn)** bên cạnh STUN để kết nối WebRTC P2P vẫn hoạt động ổn định khi cả hai máy đều nằm sau Symmetric NAT / Firewall doanh nghiệp nghiêm ngặt (không cần fallback về WebSocket TCP).

2. **Truyền âm thanh 2 chiều (Bi-directional Audio Streaming):**
   - Thu âm thanh hệ thống (Desktop Loopback Audio qua WASAPI trên Windows hoặc CoreAudio trên macOS) và gắn AudioTrack vào luồng WebRTC sử dụng codec Opus.

3. **Tính năng truyền tệp tin (File Transfer):**
   - Xây dựng kênh truyền dữ liệu nhị phân chuyên dụng qua WebRTC DataChannel cho phép kéo thả (Drag & Drop) tệp tin hai chiều giữa trình duyệt Web và máy Host.

4. **Đồng bộ hóa Clipboard hai chiều (Clipboard Synchronization):**
   - Tự động đồng bộ nội dung sao chép (văn bản, link URL) giữa khay nhớ tạm của máy Host và Web Viewer theo thời gian thực.

5. **Mã hóa đầu cuối tầng ứng dụng & Xác thực nâng cao:**
   - WebRTC đã có mã hóa DTLS/SRTP ở tầng truyền tải; có thể nâng cấp thêm cơ chế băm PIN (bcrypt) và xác thực Token/TLS (`wss://`, `https://`) cho cả chế độ WebSocket Relay.

6. **Hỗ trợ đa màn hình (Multi-monitor Support):**
   - Bổ sung tùy chọn cho phép Viewer chuyển đổi qua lại giữa các màn hình (Monitor 1, Monitor 2) khi máy Host dùng nhiều màn hình.

---

## KẾT QUẢ THỰC NGHIỆM

1. **Hiệu năng truyền tải:**
   - Chế độ **WebRTC P2P (UDP):** Đạt tốc độ khung hình mượt mà **25 — 30+ FPS** (tùy cấu hình FPS lên tới 60), độ trễ thấp hơn rõ rệt so với truyền JPEG qua TCP relay trong cùng mạng Wi-Fi/LAN.
   - Chế độ **WebSocket Relay (TCP):** Đạt **25 — 30 FPS** ổn định trong mạng nội bộ (LAN / Wi-Fi), độ trễ RTT duy trì mức thấp (**< 35ms** trong LAN), băng thông trung bình **~400 KB/s — 900 KB/s** ở mức Quality 60%.
2. **Khả năng chịu lỗi & Tương tác thực tế:**
   - Tự động chuyển từ WebRTC sang WebSocket Relay sau timeout (10s) nếu kết nối ICE thất bại hoặc Host không hỗ trợ `aiortc`.
   - Khi ngắt kết nối đột ngột một bên, `ConnectionManager` tự động dọn dẹp phòng và giải phóng tài nguyên peer; phía Web Viewer và Agent tự động thử kết nối lại sau mỗi 3 giây.
   - Cơ chế **Local Input Priority** bảo vệ quyền ưu tiên cho người ngồi trực tiếp trước máy Host (tạm khóa điều khiển từ xa 2.0s) và nhận diện chính xác thao tác thật/giả lập trên Windows thông qua cờ `LLKHF_INJECTED` / `LLMHF_INJECTED`.

# MODULE: CLIENT

Mục này chứa 2 thành phần Client của dự án:

1. **`agent/` (Desktop Host Agent):** 
   - Ứng dụng Python (hỗ trợ giao diện Tkinter và chế độ `--no-gui`) chạy trên máy tính bị điều khiển.
   - Hỗ trợ truyền hình ảnh **Hybrid**: ưu tiên **WebRTC P2P (`aiortc` + `av`)** qua UDP kèm DataChannel (`mouse`, `control`), và tự động fallback sang **WebSocket Relay (JPEG Binary Frames)**.
   - Tích hợp **Local Input Priority** (tự nhận diện thao tác vật lý trên máy Host thông qua Windows Kernel flags `LLKHF_INJECTED` / `LLMHF_INJECTED` để không xung đột khi gõ nhanh từ xa).
2. **`web/` (Web Viewer Controller):**
   - Ứng dụng React chạy trên trình duyệt web của người điều khiển.
   - Quản lý kết nối qua hook `useRemoteTransport`, hiển thị linh hoạt qua `<video>` (WebRTC) hoặc `<canvas>` (WebSocket JPEG), hỗ trợ chuyển đổi chế độ mạng trực tiếp và theo dõi `NetworkHUD` thời gian thực.

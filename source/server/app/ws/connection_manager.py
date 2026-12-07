import asyncio
from collections import deque
import json
import logging
import uuid
from typing import Deque, Dict, Optional
from fastapi import WebSocket

logger = logging.getLogger("relay.manager")


class ViewerSender:
    """Bộ gửi bất đồng bộ cho từng Web Viewer:
    - Hàng đợi text (PONG, Signaling, trạng thái) luôn được ưu tiên gửi trước.
    - Khe chứa ảnh nhị phân dung lượng 1 (Latest-Frame): nếu Viewer nhận chậm và có frame mới hơn,
      frame cũ chưa gửi sẽ bị ghi đè/vứt bỏ ngay lập tức, không làm nghẽn vòng lặp nhận của Host.
    """

    def __init__(self, device_id: str, viewer_id: str, websocket: WebSocket, on_dead):
        self.device_id = device_id
        self.viewer_id = viewer_id
        self.websocket = websocket
        self._on_dead = on_dead
        self._text_queue: Deque[str] = deque(maxlen=256)
        self._latest_frame: Optional[bytes] = None
        self._notify = asyncio.Event()
        self._closed = False
        self._task: Optional[asyncio.Task] = None

    def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    def enqueue_text(self, message: str):
        if self._closed:
            return
        self._text_queue.append(message)
        self._notify.set()

    def enqueue_frame(self, frame_bytes: bytes):
        if self._closed:
            return
        # Chỉ giữ duy nhất 1 frame mới nhất -> tự động loại bỏ frame cũ nếu Viewer chưa nhận kịp
        self._latest_frame = frame_bytes
        self._notify.set()

    def clear_pending_frame(self):
        self._latest_frame = None

    def stop(self):
        self._closed = True
        self._latest_frame = None
        self._text_queue.clear()
        self._notify.set()
        if self._task is not None and not self._task.done():
            current = asyncio.current_task()
            if self._task is not current:
                self._task.cancel()

    async def _run(self):
        try:
            while not self._closed:
                await self._notify.wait()
                self._notify.clear()

                while not self._closed:
                    # 1. Luôn ưu tiên xả toàn bộ gói text (PONG, WEBRTC_*, LOCAL_INPUT_ACTIVE...) trước
                    if self._text_queue:
                        msg = self._text_queue.popleft()
                        await asyncio.wait_for(self.websocket.send_text(msg), timeout=2.0)
                        continue

                    # 2. Chỉ gửi 1 frame mới nhất hiện có rồi quay lại kiểm tra text_queue ngay
                    if self._latest_frame is not None:
                        frame = self._latest_frame
                        self._latest_frame = None
                        await asyncio.wait_for(self.websocket.send_bytes(frame), timeout=2.0)
                        continue

                    break
        except asyncio.CancelledError:
            pass
        except Exception as e:
            if not self._closed:
                logger.warning(f"Sender failed for viewer {self.viewer_id} of {self.device_id}: {e}")
                self._closed = True
                await self._on_dead(self.device_id, self.viewer_id)


class RemoteSessionRoom:
    """Đại diện cho 1 phòng kết nối giữa 1 Host Agent và các Web Viewers"""
    def __init__(self, device_id: str):
        self.device_id: str = device_id
        self.host_ws: WebSocket | None = None
        self.viewers: Dict[str, WebSocket] = {}
        self.viewer_senders: Dict[str, ViewerSender] = {}
        self.viewer_modes: Dict[str, str] = {}
        self.host_capabilities: Optional[dict] = None


class ConnectionManager:
    """Quản lý các kết nối WebSocket và điều phối gói tin theo mô hình Hybrid Relay/Signaling"""
    def __init__(self):
        self.rooms: Dict[str, RemoteSessionRoom] = {}

    def _get_or_create_room(self, device_id: str) -> RemoteSessionRoom:
        if device_id not in self.rooms:
            self.rooms[device_id] = RemoteSessionRoom(device_id)
        return self.rooms[device_id]

    async def connect_host(self, device_id: str, websocket: WebSocket) -> bool:
        """Chấp nhận kết nối từ Host Agent"""
        await websocket.accept()
        room = self._get_or_create_room(device_id)

        # Nếu đã có host cũ đang nối, ngắt host cũ
        if room.host_ws and room.host_ws != websocket:
            try:
                await room.host_ws.close(code=1000, reason="New host instance connected")
            except Exception:
                pass

        room.host_ws = websocket
        room.host_capabilities = None
        logger.info(f"[HOST_CONNECTED] Device {device_id} connected as host.")

        # Thông báo cho các viewers đang chờ biết Host đã online
        await self.broadcast_to_viewers(device_id, json.dumps({"type": "HOST_STATUS", "status": "online"}))

        # Thông báo cho Host biết các viewers đang chờ sẵn trong phòng
        if room.viewers:
            viewer_count = len(room.viewers)
            for viewer_id in list(room.viewers.keys()):
                try:
                    await room.host_ws.send_text(json.dumps({
                        "type": "VIEWER_STATUS",
                        "connected": True,
                        "viewer_id": viewer_id,
                        "event": "joined",
                        "viewer_count": viewer_count,
                    }))
                except Exception:
                    break
        return True

    async def disconnect_host(self, device_id: str, websocket: WebSocket):
        """Xử lý khi Host Agent ngắt kết nối"""
        room = self.rooms.get(device_id)
        if room and room.host_ws == websocket:
            room.host_ws = None
            room.host_capabilities = None
            logger.info(f"[HOST_DISCONNECTED] Device {device_id} host disconnected.")
            await self.broadcast_to_viewers(
                device_id,
                json.dumps({
                    "type": "HOST_STATUS",
                    "status": "offline",
                    "message": "Mất tín hiệu từ máy Host.",
                }),
            )
            self._cleanup_room_if_empty(device_id)

    async def connect_viewer(self, device_id: str, websocket: WebSocket) -> str:
        """Chấp nhận kết nối từ Web Viewer và cấp phát viewer_id (UUID) duy nhất"""
        await websocket.accept()
        room = self._get_or_create_room(device_id)
        viewer_id = str(uuid.uuid4())
        sender = ViewerSender(device_id, viewer_id, websocket, self._remove_viewer_and_notify)
        room.viewers[viewer_id] = websocket
        room.viewer_senders[viewer_id] = sender
        room.viewer_modes[viewer_id] = "connecting"
        logger.info(f"[VIEWER_CONNECTED] Viewer {viewer_id} joined device {device_id}. Total viewers: {len(room.viewers)}")

        # Gửi định danh viewer_id, trạng thái hiện tại của host, và capabilities (nếu có) theo đúng thứ tự
        host_status = "online" if room.host_ws else "offline"
        sender.enqueue_text(json.dumps({"type": "VIEWER_IDENTITY", "viewer_id": viewer_id}))
        sender.enqueue_text(json.dumps({"type": "HOST_STATUS", "status": host_status}))
        if room.host_capabilities is not None:
            sender.enqueue_text(json.dumps(room.host_capabilities))
        sender.start()

        # Thông báo có người kết nối kèm viewer_id cho Host Agent
        if room.host_ws:
            try:
                await room.host_ws.send_text(json.dumps({
                    "type": "VIEWER_STATUS",
                    "connected": True,
                    "viewer_id": viewer_id,
                    "event": "joined",
                    "viewer_count": len(room.viewers),
                }))
            except Exception:
                pass

        return viewer_id

    async def _remove_viewer_and_notify(self, device_id: str, viewer_id: str):
        """Gỡ viewer khỏi phòng, dừng sender task và báo VIEWER_STATUS (left) cho Host để dọn tài nguyên"""
        room = self.rooms.get(device_id)
        if not room or viewer_id not in room.viewers:
            return

        room.viewers.pop(viewer_id, None)
        room.viewer_modes.pop(viewer_id, None)
        sender = room.viewer_senders.pop(viewer_id, None)
        if sender is not None:
            sender.stop()
        logger.info(f"[VIEWER_DISCONNECTED] Viewer {viewer_id} left device {device_id}. Remaining: {len(room.viewers)}")

        if room.host_ws:
            try:
                has_viewers = len(room.viewers) > 0
                await room.host_ws.send_text(json.dumps({
                    "type": "VIEWER_STATUS",
                    "connected": has_viewers,
                    "viewer_id": viewer_id,
                    "event": "left",
                    "viewer_count": len(room.viewers),
                }))
            except Exception:
                pass

        self._cleanup_room_if_empty(device_id)

    async def disconnect_viewer(self, device_id: str, viewer_id: str, websocket: WebSocket):
        """Xử lý khi Web Viewer ngắt kết nối"""
        room = self.rooms.get(device_id)
        if room and room.viewers.get(viewer_id) == websocket:
            await self._remove_viewer_and_notify(device_id, viewer_id)

    def set_host_capabilities(self, device_id: str, capabilities: dict):
        """Lưu thông tin năng lực của Host Agent (hỗ trợ WebRTC hay không)"""
        room = self.rooms.get(device_id)
        if room:
            room.host_capabilities = capabilities

    def set_viewer_mode(self, device_id: str, viewer_id: str, mode: str):
        """Cập nhật chế độ truyền tải hiện tại của viewer (webrtc / websocket / connecting)"""
        room = self.rooms.get(device_id)
        if room and viewer_id in room.viewers and mode in ("webrtc", "websocket", "connecting"):
            room.viewer_modes[viewer_id] = mode
            if mode == "webrtc":
                sender = room.viewer_senders.get(viewer_id)
                if sender is not None:
                    sender.clear_pending_frame()

    async def send_to_viewer(self, device_id: str, viewer_id: str, message: str) -> bool:
        """Định tuyến gói tin Signaling/PONG 1-1 ưu tiên cao tới 1 Web Viewer theo viewer_id"""
        room = self.rooms.get(device_id)
        if not room:
            return False
        sender = room.viewer_senders.get(viewer_id)
        if not sender:
            return False
        sender.enqueue_text(message)
        return True

    async def forward_binary_to_viewers(self, device_id: str, frame_bytes: bytes):
        """Đưa frame JPEG mới nhất vào khe dung lượng 1 của từng Viewer (non-blocking, tự bỏ frame cũ)"""
        room = self.rooms.get(device_id)
        if not room or not room.viewer_senders:
            return

        for vid, sender in list(room.viewer_senders.items()):
            if room.viewer_modes.get(vid) != "webrtc":
                sender.enqueue_frame(frame_bytes)

    async def forward_control_to_host(self, device_id: str, event_json_str: str):
        """Chuyển tiếp lệnh điều khiển hoặc gói Signaling từ Web Viewer về cho Host Agent"""
        room = self.rooms.get(device_id)
        if not room or not room.host_ws:
            return

        try:
            await room.host_ws.send_text(event_json_str)
        except Exception as e:
            logger.warning(f"Failed to forward control to host {device_id}: {e}")

    async def broadcast_to_viewers(self, device_id: str, message: str):
        """Gửi thông điệp dạng JSON/Text ưu tiên cao đến toàn bộ Viewer của phòng"""
        room = self.rooms.get(device_id)
        if not room:
            return

        for sender in list(room.viewer_senders.values()):
            sender.enqueue_text(message)

    def is_host_online(self, device_id: str) -> bool:
        room = self.rooms.get(device_id)
        return room is not None and room.host_ws is not None

    def _cleanup_room_if_empty(self, device_id: str):
        room = self.rooms.get(device_id)
        if room and not room.host_ws and not room.viewers:
            del self.rooms[device_id]
            logger.debug(f"Room {device_id} deleted as it became empty.")


manager = ConnectionManager()

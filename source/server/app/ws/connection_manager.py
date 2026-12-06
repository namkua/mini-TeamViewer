import asyncio
import json
import logging
import uuid
from typing import Dict, Optional
from fastapi import WebSocket

logger = logging.getLogger("relay.manager")


class RemoteSessionRoom:
    """Đại diện cho 1 phòng kết nối giữa 1 Host Agent và các Web Viewers"""
    def __init__(self, device_id: str):
        self.device_id: str = device_id
        self.host_ws: WebSocket | None = None
        self.viewers: Dict[str, WebSocket] = {}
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
        room.viewers[viewer_id] = websocket
        room.viewer_modes[viewer_id] = "connecting"
        logger.info(f"[VIEWER_CONNECTED] Viewer {viewer_id} joined device {device_id}. Total viewers: {len(room.viewers)}")

        # Gửi định danh viewer_id, trạng thái hiện tại của host, và capabilities (nếu có)
        host_status = "online" if room.host_ws else "offline"
        try:
            await websocket.send_text(json.dumps({"type": "VIEWER_IDENTITY", "viewer_id": viewer_id}))
            await websocket.send_text(json.dumps({"type": "HOST_STATUS", "status": host_status}))
            if room.host_capabilities is not None:
                await websocket.send_text(json.dumps(room.host_capabilities))
        except Exception:
            pass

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
        """Gỡ viewer khỏi phòng và luôn báo VIEWER_STATUS (left) cho Host để dọn tài nguyên"""
        room = self.rooms.get(device_id)
        if not room or viewer_id not in room.viewers:
            return

        room.viewers.pop(viewer_id, None)
        room.viewer_modes.pop(viewer_id, None)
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

    async def send_to_viewer(self, device_id: str, viewer_id: str, message: str) -> bool:
        """Định tuyến gói tin Signaling 1-1 chính xác tới 1 Web Viewer theo viewer_id"""
        room = self.rooms.get(device_id)
        if not room:
            return False
        viewer_ws = room.viewers.get(viewer_id)
        if not viewer_ws:
            return False

        try:
            await viewer_ws.send_text(message)
            return True
        except Exception as e:
            logger.warning(f"Failed to send signaling to viewer {viewer_id} of {device_id}: {e}")
            await self._remove_viewer_and_notify(device_id, viewer_id)
            return False

    async def forward_binary_to_viewers(self, device_id: str, frame_bytes: bytes):
        """Chuyển tiếp luồng byte ảnh JPEG từ Host sang các Viewers đang ở chế độ WebSocket TCP Fallback"""
        room = self.rooms.get(device_id)
        if not room or not room.viewers:
            return

        targets = [
            (vid, ws)
            for vid, ws in list(room.viewers.items())
            if room.viewer_modes.get(vid) != "webrtc"
        ]
        if not targets:
            return

        async def _send_one(vid: str, viewer: WebSocket):
            try:
                await asyncio.wait_for(viewer.send_bytes(frame_bytes), timeout=2.0)
                return None
            except Exception as e:
                logger.warning(f"Failed to forward binary to viewer {vid} of {device_id}: {e}")
                return vid

        dead_viewer_ids = await asyncio.gather(*[_send_one(vid, ws) for vid, ws in targets])
        for vid in dead_viewer_ids:
            if vid:
                await self._remove_viewer_and_notify(device_id, vid)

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
        """Gửi thông điệp dạng JSON/Text đến toàn bộ Viewer của phòng"""
        room = self.rooms.get(device_id)
        if not room:
            return

        for vid, viewer in list(room.viewers.items()):
            try:
                await viewer.send_text(message)
            except Exception:
                await self._remove_viewer_and_notify(device_id, vid)

    def is_host_online(self, device_id: str) -> bool:
        room = self.rooms.get(device_id)
        return room is not None and room.host_ws is not None

    def _cleanup_room_if_empty(self, device_id: str):
        room = self.rooms.get(device_id)
        if room and not room.host_ws and not room.viewers:
            del self.rooms[device_id]
            logger.debug(f"Room {device_id} deleted as it became empty.")


manager = ConnectionManager()

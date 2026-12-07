import argparse
import asyncio
import json
import logging
import platform
import socket
import sys
import time
import requests
import websockets
from config import (
    DEFAULT_SERVER_HTTP,
    DEFAULT_SERVER_WS,
    DEFAULT_FPS,
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_WIDTH,
    DEFAULT_MAX_HEIGHT,
    setup_os_environment,
    generate_random_pin
)
from screen_capture import ScreenCapturer
from input_handler import InputHandler
from webrtc_peer import WEBRTC_AVAILABLE, WEBRTC_IMPORT_ERROR, WebRTCManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [Agent]: %(message)s"
)
logger = logging.getLogger("agent.main")


class DesktopAgent:
    """Ứng dụng Host Agent chạy ngầm trên máy tính bị điều khiển (Hybrid WebRTC + WebSocket)"""

    def __init__(
        self,
        server_http: str,
        server_ws: str,
        device_id: str | None,
        pin: str,
        gui=None,
        disable_webrtc: bool = False,
    ):
        self.server_http = server_http.rstrip("/")
        self.server_ws = server_ws.rstrip("/")
        self.device_id = device_id
        self.pin = pin
        self.target_fps = DEFAULT_FPS
        self.gui = gui

        self.capturer = ScreenCapturer(
            max_width=DEFAULT_MAX_WIDTH,
            max_height=DEFAULT_MAX_HEIGHT,
            quality=DEFAULT_JPEG_QUALITY
        )
        self.input_handler = InputHandler(physical_width=self.capturer.real_width)
        self.running = True
        self.loop = None
        self.current_ws = None
        self._last_notice_sent = 0.0
        self._last_gui_status = None

        self.webrtc_supported = WEBRTC_AVAILABLE and (not disable_webrtc)
        if disable_webrtc:
            logger.info("WebRTC P2P disabled via --no-webrtc flag. Using WebSocket Relay mode.")
        elif not WEBRTC_AVAILABLE:
            logger.warning(
                f"WebRTC dependencies (aiortc/av) unavailable ({WEBRTC_IMPORT_ERROR}). "
                "Reporting webrtc_supported=false and using WebSocket Relay."
            )
        else:
            logger.info("WebRTC P2P enabled (aiortc + av ready).")

        self.viewer_modes: dict[str, str] = {}
        self._offer_tasks: dict[str, asyncio.Task] = {}
        self._ws_stream_event: asyncio.Event | None = None
        self._force_ws_keyframe = False

        self.webrtc_manager: WebRTCManager | None = None
        if self.webrtc_supported:
            self.webrtc_manager = WebRTCManager(
                capturer=self.capturer,
                input_handler=self.input_handler,
                get_target_fps=lambda: self.target_fps,
                on_config_update=self._apply_config_update,
                on_peer_state_change=self._on_webrtc_peer_state_change,
                on_ice_candidate=self._on_webrtc_ice_candidate,
            )

    def _update_gui_status(self, text: str, color: str = "#4ade80"):
        """Chỉ cập nhật GUI khi trạng thái thay đổi để tránh nghẽn hàng đợi Tkinter."""
        if self.gui and self._last_gui_status != (text, color):
            self._last_gui_status = (text, color)
            self.gui.set_status(text, color)

    def _build_capabilities_payload(self, viewer_id: str | None = None) -> dict:
        payload = {
            "type": "CAPABILITIES",
            "webrtc_supported": self.webrtc_supported,
            "codecs": ["VP8", "H264"] if self.webrtc_supported else [],
            "screen_resolution": f"{self.capturer.real_width}x{self.capturer.real_height}",
        }
        if viewer_id:
            payload["viewer_id"] = viewer_id
        return payload

    def _sync_ws_stream_event(self):
        """Chỉ bật vòng lặp gửi JPEG qua WebSocket khi có ít nhất 1 viewer dùng chế độ websocket"""
        if self._ws_stream_event is None:
            return
        needs_ws = any(mode == "websocket" for mode in self.viewer_modes.values())
        if needs_ws:
            self._ws_stream_event.set()
        else:
            self._ws_stream_event.clear()

    def _update_sharing_gui_status(self):
        if not self.viewer_modes:
            self._update_gui_status("Sẵn sàng nhận kết nối", "#4ade80")
            return
        modes = set(self.viewer_modes.values())
        if "webrtc" in modes and "websocket" not in modes:
            self._update_gui_status("Đang chia sẻ (WebRTC P2P)", "#4ade80")
        elif "websocket" in modes and "webrtc" not in modes:
            self._update_gui_status("Đang chia sẻ (WebSocket Relay)", "#38bdf8")
        else:
            self._update_gui_status("Đang chia sẻ màn hình", "#38bdf8")

    def _on_webrtc_peer_state_change(self, viewer_id: str, state: str):
        if state == "connected" and viewer_id in self.viewer_modes:
            self.viewer_modes[viewer_id] = "webrtc"
        self._sync_ws_stream_event()
        self._update_sharing_gui_status()

    async def _on_webrtc_ice_candidate(self, viewer_id: str, candidate: dict | None):
        if not self.current_ws:
            return
        try:
            await self.current_ws.send(json.dumps({
                "type": "WEBRTC_ICE",
                "viewer_id": viewer_id,
                "candidate": candidate,
            }))
        except Exception as exc:
            logger.debug(f"Failed to send WEBRTC_ICE to {viewer_id}: {exc}")

    def _apply_config_update(self, data: dict):
        new_fps = data.get("fps")
        new_quality = data.get("quality")
        new_scale = data.get("scale")
        if new_fps:
            self.target_fps = max(5, min(int(new_fps), 60))
        self.capturer.update_quality_config(quality=new_quality, scale=new_scale)
        self._force_ws_keyframe = True

    def stop(self):
        """Dừng Agent và đóng WebSocket nếu còn mở"""
        self.running = False
        if self.loop and self.current_ws:
            try:
                async def _close():
                    if self.webrtc_manager:
                        await self.webrtc_manager.close_all()
                    try:
                        await self.current_ws.close()
                    except Exception:
                        pass
                fut = asyncio.run_coroutine_threadsafe(_close(), self.loop)
                fut.result(timeout=1.0)
            except Exception:
                pass

    def register_device(self) -> bool:
        """Đăng ký thông tin máy tính lên Relay Server qua REST API"""
        url = f"{self.server_http}/api/v1/devices/register"
        hostname = socket.gethostname()
        os_info = f"{platform.system()} {platform.release()}"
        res_str = f"{self.capturer.real_width}x{self.capturer.real_height}"

        payload = {
            "device_id": self.device_id,
            "name": hostname,
            "pin": self.pin,
            "os_info": os_info,
            "screen_resolution": res_str
        }

        try:
            res = requests.post(url, json=payload, timeout=5)
            if res.status_code == 200:
                data = res.json()
                self.device_id = data["device_id"]
                self.pin = data["pin"]
                if self.gui:
                    self.gui.update_info(self.device_id, self.pin)
                return True
            else:
                logger.error(f"Failed to register device: {res.text}")
                return False
        except Exception as e:
            logger.error(f"Could not connect to server HTTP at {url}: {e}")
            return False

    def refresh_pin(self):
        """Đổi mã PIN ngẫu nhiên mới và đăng ký lại lên Server"""
        new_pin = generate_random_pin()
        self.pin = new_pin
        logger.info(f"Đã tạo mã PIN ngẫu nhiên mới: {self.pin}")
        if self.register_device():
            if self.gui:
                self.gui.update_info(self.device_id, self.pin)
                self.gui.set_status("Đã đổi PIN mới. Sẵn sàng kết nối")

    async def run(self):
        """Vòng lặp kết nối và duy trì WebSocket với cơ chế tự động kết nối lại"""
        self.loop = asyncio.get_running_loop()
        self._ws_stream_event = asyncio.Event()
        setup_os_environment(quiet=bool(self.gui))

        # Đăng ký lấy thông tin thiết bị trước
        while not self.register_device():
            if self.gui:
                self.gui.set_status("Lỗi kết nối Server. Thử lại sau 3s...", "#ef4444")
            logger.info("Retrying server registration in 3 seconds...")
            await asyncio.sleep(3)

        ws_url = f"{self.server_ws}/ws/host/{self.device_id}?pin={self.pin}"

        while self.running:
            try:
                if self.gui:
                    self.gui.set_status("Đang kết nối tới máy chủ...", "#f59e0b")
                logger.info(f"Connecting to Relay WebSocket: {ws_url}")
                async with websockets.connect(
                    ws_url,
                    ping_interval=20,
                    ping_timeout=30,
                    max_size=10 * 1024 * 1024,  # 10MB frame buffer
                    compression=None
                ) as ws:
                    self.current_ws = ws
                    self.viewer_modes.clear()
                    self._ws_stream_event.clear()
                    self._force_ws_keyframe = True

                    # Bật TCP_NODELAY để các gói nhỏ (PONG, chuột/phím) đi ngay không bị trễ Nagle
                    try:
                        sock = ws.transport.get_extra_info("socket") if getattr(ws, "transport", None) else None
                        if sock is not None:
                            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except Exception:
                        pass

                    # Thông báo năng lực WebRTC của Host cho Server cache & Viewers
                    await ws.send(json.dumps(self._build_capabilities_payload()))

                    logger.info("Connected to Relay Server! Ready to stream screen.")
                    if self.gui:
                        self.gui.set_status("Sẵn sàng nhận kết nối", "#4ade80")

                    # Chạy đồng thời 2 luồng: Gửi ảnh màn hình (WS Fallback) và Nhận Signaling/Điều khiển
                    stream_task = asyncio.create_task(self._send_screen_loop(ws))
                    receive_task = asyncio.create_task(self._receive_control_loop(ws))

                    done, pending = await asyncio.wait(
                        [stream_task, receive_task],
                        return_when=asyncio.FIRST_COMPLETED
                    )

                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)

                    self._cancel_all_offer_tasks()
                    if self.webrtc_manager:
                        await self.webrtc_manager.close_all()
                    self.viewer_modes.clear()
                    self._ws_stream_event.clear()
                    self.current_ws = None

            except (websockets.ConnectionClosed, websockets.WebSocketException) as e:
                logger.warning(f"WebSocket disconnected ({e}). Reconnecting in 3 seconds...")
                if self.gui:
                    self.gui.set_status("Mất kết nối mạng. Đang thử lại...", "#ef4444")
            except Exception as e:
                logger.error(f"Unexpected error: {e}. Reconnecting in 3 seconds...")
                if self.gui:
                    self.gui.set_status("Mất kết nối máy chủ. Đang thử lại...", "#ef4444")

            if self.running:
                await asyncio.sleep(3)

    async def _send_screen_loop(self, ws):
        """Vòng lặp pipeline JPEG qua WebSocket (bỏ gửi frame trùng khi màn hình đứng yên để giữ Ping thấp)"""
        loop = asyncio.get_running_loop()
        idle_keepalive_interval = 1.5  # Gửi tối thiểu 1 frame giữ trạng thái mỗi 1.5s khi đứng yên

        while True:
            if not self._ws_stream_event.is_set():
                await self._ws_stream_event.wait()
                continue

            self._force_ws_keyframe = True
            last_sent_ts = 0.0
            next_frame_fut = loop.run_in_executor(None, self.capturer.capture_jpeg_if_changed)

            while self._ws_stream_event.is_set():
                start_time = time.monotonic()

                # 1. Chờ frame đang chụp hoàn tất (không block asyncio event loop)
                jpeg_bytes, changed = await next_frame_fut

                if not self._ws_stream_event.is_set():
                    break

                # 2. Bắt đầu chụp frame tiếp theo ngay trên thread khác song song với lúc gửi socket
                next_frame_fut = loop.run_in_executor(None, self.capturer.capture_jpeg_if_changed)

                # 3. Chỉ gửi qua mạng khi màn hình có thay đổi, có yêu cầu force keyframe, hoặc quá 1.5s keepalive
                now = time.monotonic()
                force_send = self._force_ws_keyframe
                if force_send:
                    self._force_ws_keyframe = False

                if changed or force_send or (now - last_sent_ts >= idle_keepalive_interval):
                    try:
                        await ws.send(jpeg_bytes)
                        last_sent_ts = now
                    except Exception as e:
                        logger.debug(f"Failed to send frame: {e}")
                        return

                # 4. Điều tiết FPS ổn định
                elapsed = time.monotonic() - start_time
                sleep_duration = max(0.001, (1.0 / self.target_fps) - elapsed)
                await asyncio.sleep(sleep_duration)

    def _cancel_offer_task(self, viewer_id: str):
        prev = self._offer_tasks.pop(viewer_id, None)
        if prev and not prev.done():
            prev.cancel()

    def _cancel_all_offer_tasks(self):
        for viewer_id in list(self._offer_tasks.keys()):
            self._cancel_offer_task(viewer_id)

    async def _handle_webrtc_offer(self, ws, viewer_id: str, data: dict):
        if not self.webrtc_manager:
            if ws is self.current_ws:
                try:
                    await ws.send(json.dumps(self._build_capabilities_payload(viewer_id=viewer_id)))
                except Exception:
                    pass
            return
        try:
            answer = await self.webrtc_manager.handle_offer(
                viewer_id=viewer_id,
                sdp=data.get("sdp", ""),
                sdp_type=data.get("sdp_type", "offer"),
            )
            if ws is self.current_ws:
                await ws.send(json.dumps(answer))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"[WebRTC] Failed handling offer from {viewer_id}: {exc}")
            if ws is self.current_ws:
                try:
                    await ws.send(json.dumps({
                        "type": "CAPABILITIES",
                        "viewer_id": viewer_id,
                        "webrtc_supported": False,
                        "codecs": [],
                        "reason": str(exc),
                    }))
                except Exception:
                    pass
        finally:
            if self._offer_tasks.get(viewer_id) is asyncio.current_task():
                self._offer_tasks.pop(viewer_id, None)

    async def _receive_control_loop(self, ws):
        """Vòng lặp nhận Signaling WebRTC và gói tin điều khiển JSON từ Web Viewer"""
        while True:
            try:
                message = await ws.recv()
                if not isinstance(message, str):
                    continue

                data = json.loads(message)
                pkt_type = data.get("type")
                viewer_id = data.get("viewer_id")

                if pkt_type == "PING":
                    # Phản hồi PONG tức thì để Web tính toán RTT Ping
                    pong_payload = {"type": "PONG", "timestamp": data.get("timestamp")}
                    if viewer_id:
                        pong_payload["viewer_id"] = viewer_id
                    await ws.send(json.dumps(pong_payload))

                elif pkt_type == "CONFIG_UPDATE":
                    self._apply_config_update(data)

                elif pkt_type == "VIEWER_STATUS":
                    event = data.get("event")
                    connected = data.get("connected", False)
                    if viewer_id and event == "joined":
                        self.viewer_modes[viewer_id] = "connecting" if self.webrtc_supported else "websocket"
                        if not self.webrtc_supported:
                            self._force_ws_keyframe = True
                        await ws.send(json.dumps(self._build_capabilities_payload(viewer_id=viewer_id)))
                    elif viewer_id and event == "left":
                        self._cancel_offer_task(viewer_id)
                        self.viewer_modes.pop(viewer_id, None)
                        if self.webrtc_manager:
                            await self.webrtc_manager.close_peer(viewer_id)
                    elif not viewer_id and not connected:
                        self._cancel_all_offer_tasks()
                        self.viewer_modes.clear()
                    self._sync_ws_stream_event()
                    self._update_sharing_gui_status()

                elif pkt_type == "SWITCH_TRANSPORT":
                    mode = data.get("mode")
                    vid = viewer_id or "default"
                    if mode == "websocket":
                        self._cancel_offer_task(vid)
                        self.viewer_modes[vid] = "websocket"
                        self._force_ws_keyframe = True
                        if self.webrtc_manager:
                            await self.webrtc_manager.close_peer(vid)
                    elif mode == "webrtc" and self.webrtc_supported:
                        self.viewer_modes[vid] = "webrtc"
                    self._sync_ws_stream_event()
                    self._update_sharing_gui_status()

                elif pkt_type == "WEBRTC_OFFER":
                    vid = viewer_id or "default"
                    if vid not in self.viewer_modes:
                        self.viewer_modes[vid] = "connecting" if self.webrtc_supported else "websocket"
                    self._cancel_offer_task(vid)
                    self._offer_tasks[vid] = asyncio.create_task(self._handle_webrtc_offer(ws, vid, data))

                elif pkt_type == "WEBRTC_ICE":
                    if self.webrtc_manager:
                        await self.webrtc_manager.handle_ice(viewer_id or "default", data.get("candidate"))

                elif pkt_type == "VIEWER_JOINED":
                    vid = viewer_id or "default"
                    if vid not in self.viewer_modes:
                        self.viewer_modes[vid] = "connecting" if self.webrtc_supported else "websocket"
                        if not self.webrtc_supported:
                            self._force_ws_keyframe = True
                        self._sync_ws_stream_event()
                    elif self.viewer_modes[vid] == "websocket":
                        self._force_ws_keyframe = True
                    self._update_sharing_gui_status()

                else:
                    # Sự kiện chuột hoặc bàn phím qua WebSocket fallback
                    self._update_sharing_gui_status()
                    handled = self.input_handler.handle_packet(
                        data,
                        self.capturer.real_width,
                        self.capturer.real_height
                    )
                    # Nếu bị chặn bởi Local Input Priority, gửi thông báo cảnh báo về Web Viewer
                    if not handled and (time.time() - self._last_notice_sent > 1.0):
                        self._last_notice_sent = time.time()
                        notice = json.dumps({
                            "type": "LOCAL_INPUT_ACTIVE",
                            "message": "Người ngồi máy thật đang thao tác. Tạm khóa điều khiển từ xa.",
                            "timeout": 2.0
                        })
                        await ws.send(notice)

            except Exception as e:
                logger.debug(f"Receive loop error: {e}")
                break


def main():
    parser = argparse.ArgumentParser(description="Remote Desktop Host Agent (PTIT LTM)")
    parser.add_argument("--server", default=DEFAULT_SERVER_HTTP, help="Địa chỉ HTTP của Server (VD: http://localhost:8000)")
    parser.add_argument("--ws", default=DEFAULT_SERVER_WS, help="Địa chỉ WebSocket của Server (VD: ws://localhost:8000)")
    parser.add_argument("--id", default=None, help="Mã thiết bị mong muốn (6 số). Mặc định để trống để server tự sinh")
    parser.add_argument("--pin", default=None, help="Mã PIN kết nối bảo mật (mặc định: sinh ngẫu nhiên)")
    parser.add_argument("--mock", action="store_true", help="Chạy ở chế độ mô phỏng màn hình (cho headless/Docker)")
    parser.add_argument("--no-gui", "--headless", action="store_true", dest="headless", help="Chạy chế độ terminal không bật giao diện đồ họa")
    parser.add_argument("--no-webrtc", action="store_true", help="Tắt WebRTC P2P, chỉ dùng WebSocket Relay (TCP)")

    args = parser.parse_args()

    # 1. Device ID: Mặc định None để Server tự sinh mã ngẫu nhiên cho mỗi phiên
    device_id = args.id

    # 2. PIN: Tự động sinh ngẫu nhiên 6 số nếu không truyền --pin
    pin = args.pin or generate_random_pin()

    # 3. Khởi tạo GUI Tkinter nếu môi trường hỗ trợ
    gui = None
    if not args.headless:
        try:
            from gui import AgentGUI
            gui = AgentGUI()
        except Exception as e:
            logger.info(f"Khởi động chế độ Terminal (Giao diện Tkinter không khả dụng: {e})")

    agent = DesktopAgent(
        server_http=args.server,
        server_ws=args.ws,
        device_id=device_id,
        pin=pin,
        gui=gui,
        disable_webrtc=args.no_webrtc,
    )
    if args.mock:
        agent.capturer.is_mock = True

    if gui:
        # Tắt in log ra terminal khi đã bật giao diện GUI
        logging.getLogger().setLevel(logging.WARNING)

        gui.on_change_pin = agent.refresh_pin
        gui.on_close = agent.stop

        import threading
        # Chạy luồng streaming WebSocket của Agent trong background
        agent_thread = threading.Thread(target=lambda: asyncio.run(agent.run()), daemon=True)
        agent_thread.start()

        # Chạy giao diện Tkinter trên Main Thread
        try:
            gui.start()
        except KeyboardInterrupt:
            agent.stop()
            sys.exit(0)
    else:
        try:
            asyncio.run(agent.run())
        except KeyboardInterrupt:
            print("\n[INFO] Đang dừng Host Agent...")
            agent.stop()
            sys.exit(0)


if __name__ == "__main__":
    main()

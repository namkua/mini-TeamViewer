import asyncio
import fractions
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

logger = logging.getLogger("agent.webrtc")

DEFAULT_STUN_URL = "stun:stun.l.google.com:19302"

try:
    import av
    from aiortc import (
        RTCConfiguration,
        RTCIceServer,
        RTCPeerConnection,
        RTCSessionDescription,
        VideoStreamTrack,
    )
    from aiortc.mediastreams import MediaStreamError
    from aiortc.sdp import candidate_from_sdp

    WEBRTC_AVAILABLE = True
    WEBRTC_IMPORT_ERROR: Optional[str] = None
except ImportError as exc:
    av = None
    RTCConfiguration = None
    RTCIceServer = None
    RTCPeerConnection = None
    RTCSessionDescription = None
    VideoStreamTrack = object  # type: ignore[assignment,misc]
    MediaStreamError = RuntimeError  # type: ignore[assignment,misc]
    candidate_from_sdp = None
    WEBRTC_AVAILABLE = False
    WEBRTC_IMPORT_ERROR = str(exc)


@dataclass
class PeerSession:
    """Trạng thái kết nối WebRTC cho một Web Viewer cụ thể"""

    pc: Any = None
    track: Any = None
    channels: Dict[str, Any] = field(default_factory=dict)
    pending_ice: List[Optional[dict]] = field(default_factory=list)
    remote_set: bool = False
    state: str = "new"
    last_notice_sent: float = 0.0


class ScreenVideoTrack(VideoStreamTrack):  # type: ignore[misc]
    """Track video WebRTC bọc ScreenCapturer (mss + resize) → av.VideoFrame cho VP8/H.264"""

    kind = "video"
    VIDEO_CLOCK_RATE = 90000
    VIDEO_TIME_BASE = fractions.Fraction(1, 90000)

    def __init__(self, capturer, get_target_fps: Callable[[], int]):
        super().__init__()
        self.capturer = capturer
        self._get_target_fps = get_target_fps
        self._start = time.monotonic()
        self._last_frame_ts = 0.0

    async def recv(self):
        if getattr(self, "readyState", "live") != "live":
            raise MediaStreamError

        target_fps = max(5, min(int(self._get_target_fps()), 60))
        frame_interval = 1.0 / target_fps

        now = time.monotonic()
        if self._last_frame_ts > 0.0:
            wait_sec = frame_interval - (now - self._last_frame_ts)
            if wait_sec > 0.001:
                await asyncio.sleep(wait_sec)
                if getattr(self, "readyState", "live") != "live":
                    raise MediaStreamError
                now = time.monotonic()
        self._last_frame_ts = now

        loop = asyncio.get_running_loop()
        img = await loop.run_in_executor(None, self.capturer.capture_rgb_image)
        if getattr(self, "readyState", "live") != "live":
            raise MediaStreamError

        frame = av.VideoFrame.from_image(img)
        frame.pts = int((now - self._start) * self.VIDEO_CLOCK_RATE)
        frame.time_base = self.VIDEO_TIME_BASE
        return frame


class WebRTCManager:
    """Quản lý các kết nối RTCPeerConnection 1-1 theo từng viewer_id trên Host Agent"""

    def __init__(
        self,
        capturer,
        input_handler,
        get_target_fps: Callable[[], int],
        on_config_update: Callable[[dict], None],
        on_peer_state_change: Callable[[str, str], None],
        on_ice_candidate: Optional[Callable[[str, Optional[dict]], Awaitable[None]]] = None,
        stun_url: str = DEFAULT_STUN_URL,
    ):
        self.capturer = capturer
        self.input_handler = input_handler
        self.get_target_fps = get_target_fps
        self.on_config_update = on_config_update
        self.on_peer_state_change = on_peer_state_change
        self.on_ice_candidate = on_ice_candidate
        self.stun_url = stun_url
        self.peers: Dict[str, PeerSession] = {}
        self._offer_locks: Dict[str, asyncio.Lock] = {}

    def _get_or_init_peer(self, viewer_id: str) -> PeerSession:
        peer = self.peers.get(viewer_id)
        if peer is None:
            peer = PeerSession()
            self.peers[viewer_id] = peer
        return peer

    def _get_offer_lock(self, viewer_id: str) -> asyncio.Lock:
        lock = self._offer_locks.get(viewer_id)
        if lock is None:
            lock = asyncio.Lock()
            self._offer_locks[viewer_id] = lock
        return lock

    async def handle_offer(self, viewer_id: str, sdp: str, sdp_type: str = "offer") -> dict:
        """Nhận SDP Offer từ Viewer, gắn ScreenVideoTrack + DataChannels và trả về SDP Answer"""
        if not WEBRTC_AVAILABLE:
            raise RuntimeError(f"WebRTC dependencies unavailable: {WEBRTC_IMPORT_ERROR}")

        async with self._get_offer_lock(viewer_id):
            existing = self.peers.get(viewer_id)
            if existing and existing.pc is not None:
                await self.close_peer(viewer_id)

            pc = RTCPeerConnection(
                configuration=RTCConfiguration(
                    iceServers=[RTCIceServer(urls=[self.stun_url])]
                )
            )
            peer = self._get_or_init_peer(viewer_id)
            peer.pc = pc
            peer.state = "connecting"

            @pc.on("datachannel")
            def on_datachannel(channel):
                if self.peers.get(viewer_id) is not peer:
                    return
                logger.info(f"[WebRTC] DataChannel '{channel.label}' opened for viewer {viewer_id}")
                peer.channels[channel.label] = channel

                @channel.on("message")
                def on_message(message):
                    if self.peers.get(viewer_id) is not peer:
                        return
                    self._handle_datachannel_message(viewer_id, peer, channel, message)

            @pc.on("connectionstatechange")
            def on_connectionstatechange():
                if self.peers.get(viewer_id) is not peer:
                    return
                state = pc.connectionState
                peer.state = state
                logger.info(f"[WebRTC] Peer {viewer_id} connectionState -> {state}")
                try:
                    self.on_peer_state_change(viewer_id, state)
                except Exception as exc:
                    logger.debug(f"on_peer_state_change error: {exc}")

                if state in ("failed", "closed"):
                    asyncio.create_task(self.close_peer(viewer_id))

            @pc.on("icecandidate")
            def on_icecandidate(candidate):
                if self.on_ice_candidate is None or self.peers.get(viewer_id) is not peer:
                    return
                if candidate is None:
                    payload = None
                else:
                    payload = {
                        "candidate": f"candidate:{candidate.to_sdp()}"
                        if hasattr(candidate, "to_sdp")
                        else getattr(candidate, "candidate", ""),
                        "sdpMid": getattr(candidate, "sdpMid", "0"),
                        "sdpMLineIndex": getattr(candidate, "sdpMLineIndex", 0),
                    }
                asyncio.create_task(self.on_ice_candidate(viewer_id, payload))

            await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type=sdp_type))

            track = ScreenVideoTrack(self.capturer, self.get_target_fps)
            peer.track = track
            video_transceiver = next(
                (t for t in pc.getTransceivers() if t.kind == "video"),
                None,
            )
            if video_transceiver is not None:
                video_transceiver.direction = "sendonly"
                video_transceiver.sender.replaceTrack(track)
            else:
                pc.addTrack(track)

            peer.remote_set = True
            if peer.pending_ice:
                queued = list(peer.pending_ice)
                peer.pending_ice.clear()
                for cand in queued:
                    await self._add_ice_candidate(pc, cand)

            answer = await pc.createAnswer()
            await pc.setLocalDescription(answer)

            return {
                "type": "WEBRTC_ANSWER",
                "viewer_id": viewer_id,
                "sdp": pc.localDescription.sdp,
                "sdp_type": pc.localDescription.type,
            }

    def _handle_datachannel_message(self, viewer_id: str, peer: PeerSession, channel, message):
        """Xử lý các gói điều khiển nhận qua 2 DataChannel 'mouse' và 'control'"""
        try:
            raw = message.decode("utf-8") if isinstance(message, (bytes, bytearray)) else message
            data = json.loads(raw)
        except Exception as exc:
            logger.debug(f"[WebRTC] Invalid DataChannel JSON from {viewer_id}: {exc}")
            return

        pkt_type = data.get("type")
        if pkt_type == "PING":
            if getattr(channel, "readyState", None) == "open":
                try:
                    channel.send(json.dumps({"type": "PONG", "timestamp": data.get("timestamp")}))
                except Exception:
                    pass
            return

        if pkt_type == "CONFIG_UPDATE":
            try:
                self.on_config_update(data)
            except Exception as exc:
                logger.debug(f"[WebRTC] Failed to apply CONFIG_UPDATE: {exc}")
            return

        if pkt_type in ("MOUSE_MOVE", "MOUSE_CLICK", "MOUSE_SCROLL", "KEY_EVENT"):
            handled = self.input_handler.handle_packet(
                data,
                self.capturer.real_width,
                self.capturer.real_height,
            )
            if not handled and (time.time() - peer.last_notice_sent > 1.0):
                peer.last_notice_sent = time.time()
                reply_ch = peer.channels.get("control") or channel
                if reply_ch and getattr(reply_ch, "readyState", None) == "open":
                    try:
                        reply_ch.send(json.dumps({
                            "type": "LOCAL_INPUT_ACTIVE",
                            "message": "Người ngồi máy thật đang thao tác. Tạm khóa điều khiển từ xa.",
                            "timeout": 2.0,
                        }))
                    except Exception:
                        pass

    async def handle_ice(self, viewer_id: str, candidate: Optional[dict]):
        """Nhận ICE Candidate từ Viewer; hàng đợi lại nếu chưa xong setRemoteDescription"""
        if not WEBRTC_AVAILABLE:
            return
        peer = self._get_or_init_peer(viewer_id)
        if peer.pc is None or not peer.remote_set:
            peer.pending_ice.append(candidate)
            return
        await self._add_ice_candidate(peer.pc, candidate)

    async def _add_ice_candidate(self, pc, candidate: Optional[dict]):
        if not candidate:
            return
        cand_str = candidate.get("candidate", "") if isinstance(candidate, dict) else ""
        if not cand_str:
            return
        if cand_str.startswith("candidate:"):
            cand_str = cand_str[len("candidate:"):]
        try:
            ice_cand = candidate_from_sdp(cand_str)
            ice_cand.sdpMid = candidate.get("sdpMid")
            ice_cand.sdpMLineIndex = candidate.get("sdpMLineIndex")
            await pc.addIceCandidate(ice_cand)
        except Exception as exc:
            logger.debug(f"[WebRTC] Ignoring unparseable ICE candidate ({exc})")

    async def close_peer(self, viewer_id: str):
        """Đóng RTCPeerConnection và dừng ScreenVideoTrack của một viewer_id"""
        peer = self.peers.pop(viewer_id, None)
        if peer is None:
            return

        if peer.track is not None:
            try:
                peer.track.stop()
            except Exception:
                pass

        if peer.pc is not None:
            try:
                await peer.pc.close()
            except Exception:
                pass

        lock = self._offer_locks.get(viewer_id)
        if lock is not None and not lock.locked():
            self._offer_locks.pop(viewer_id, None)

        try:
            self.on_peer_state_change(viewer_id, "closed")
        except Exception:
            pass

    async def close_all(self):
        """Đóng toàn bộ kết nối WebRTC khi Agent ngắt hoặc dừng"""
        viewer_ids = list(self.peers.keys())
        if viewer_ids:
            await asyncio.gather(*(self.close_peer(vid) for vid in viewer_ids), return_exceptions=True)
        self._offer_locks.clear()

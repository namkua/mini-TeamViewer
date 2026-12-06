import json
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.ws.connection_manager import manager
from app.services.device_service import verify_device_credentials, set_device_online_status

logger = logging.getLogger("relay.ws")
router = APIRouter()

SIGNALING_AND_IDENTIFIED_TYPES = {
    "WEBRTC_OFFER",
    "WEBRTC_ANSWER",
    "WEBRTC_ICE",
    "SWITCH_TRANSPORT",
    "CAPABILITIES",
    "PING",
    "VIEWER_JOINED",
}


@router.websocket("/ws/host/{device_id}")
async def websocket_host_endpoint(
    websocket: WebSocket,
    device_id: str,
    pin: str = Query(...),
    db: AsyncSession = Depends(get_db)
):
    """
    Endpoint dành cho Host Agent (máy bị điều khiển):
    - Xác thực device_id & pin
    - Nhận luồng nhị phân (Binary Frames) của ảnh chụp màn hình JPEG và chuyển tiếp sang Viewers ở chế độ WebSocket
    - Định tuyến các gói Signaling WebRTC (WEBRTC_ANSWER, WEBRTC_ICE, CAPABILITIES) 1-1 theo viewer_id
    """
    # 1. Xác thực thiết bị
    is_valid, device = await verify_device_credentials(db, device_id, pin)
    if not is_valid:
        await websocket.close(code=4003, reason="Invalid Device ID or PIN")
        logger.warning(f"[REJECT_HOST] Device {device_id} auth failed.")
        return

    # 2. Chấp nhận kết nối vào phòng Relay
    await manager.connect_host(device_id, websocket)
    await set_device_online_status(db, device_id, True)

    try:
        while True:
            # Nhận gói tin từ Agent (có thể là bytes hoặc text)
            message = await websocket.receive()

            if message.get("type") == "websocket.disconnect":
                logger.info(f"Host {device_id} disconnected (code={message.get('code')}).")
                break
            if "bytes" in message and message["bytes"]:
                # Gói tin nhị phân JPEG frame (chỉ chuyển tiếp cho viewers dùng WebSocket Relay)
                await manager.forward_binary_to_viewers(device_id, message["bytes"])
            elif "text" in message and message["text"]:
                text = message["text"]
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    await manager.broadcast_to_viewers(device_id, text)
                    continue

                pkt_type = data.get("type")
                target_viewer_id = data.get("viewer_id")

                if pkt_type == "CAPABILITIES":
                    if target_viewer_id:
                        await manager.send_to_viewer(device_id, target_viewer_id, text)
                    else:
                        # Chỉ cache năng lực chung của Host khi là gói broadcast toàn phòng
                        manager.set_host_capabilities(device_id, data)
                        await manager.broadcast_to_viewers(device_id, text)
                elif target_viewer_id:
                    # Định tuyến 1-1 cho WEBRTC_ANSWER, WEBRTC_OFFER, WEBRTC_ICE, SWITCH_TRANSPORT, PONG...
                    await manager.send_to_viewer(device_id, target_viewer_id, text)
                else:
                    await manager.broadcast_to_viewers(device_id, text)

    except WebSocketDisconnect as e:
        logger.info(f"Host {device_id} disconnected (code={e.code}).")
    except Exception as e:
        logger.error(f"Error on host websocket {device_id}: {e}")
    finally:
        await manager.disconnect_host(device_id, websocket)
        await set_device_online_status(db, device_id, False)


@router.websocket("/ws/viewer/{device_id}")
async def websocket_viewer_endpoint(
    websocket: WebSocket,
    device_id: str,
    pin: str = Query(...),
    db: AsyncSession = Depends(get_db)
):
    """
    Endpoint dành cho Web Viewer (máy điều khiển):
    - Xác thực device_id & pin
    - Cấp phát viewer_id (UUID) và gắn vào các gói Signaling gửi về Host Agent
    - Nhận sự kiện chuột, bàn phím, signaling WebRTC và ping/pong (JSON text) để gửi về Host Agent
    """
    # 1. Xác thực quyền điều khiển
    is_valid, device = await verify_device_credentials(db, device_id, pin)
    if not is_valid:
        await websocket.close(code=4003, reason="Invalid Device ID or PIN")
        logger.warning(f"[REJECT_VIEWER] Viewer attempt on {device_id} failed auth.")
        return

    # 2. Chấp nhận kết nối vào phòng Relay và cấp phát viewer_id
    viewer_id = await manager.connect_viewer(device_id, websocket)

    try:
        while True:
            # Nhận sự kiện điều khiển hoặc signaling từ Web Client (JSON Text)
            event_text = await websocket.receive_text()

            try:
                data = json.loads(event_text)
            except json.JSONDecodeError:
                await manager.forward_control_to_host(device_id, event_text)
                continue

            pkt_type = data.get("type")
            if pkt_type in SIGNALING_AND_IDENTIFIED_TYPES:
                # Server ép viewer_id chính xác để tránh giả mạo hoặc gửi nhầm tab
                data["viewer_id"] = viewer_id
                if pkt_type == "SWITCH_TRANSPORT":
                    mode = data.get("mode")
                    if mode in ("webrtc", "websocket"):
                        manager.set_viewer_mode(device_id, viewer_id, mode)
                await manager.forward_control_to_host(device_id, json.dumps(data))
            else:
                await manager.forward_control_to_host(device_id, event_text)

    except WebSocketDisconnect:
        logger.info(f"Viewer {viewer_id} of {device_id} disconnected normally.")
    except Exception as e:
        logger.error(f"Error on viewer websocket {device_id} ({viewer_id}): {e}")
    finally:
        await manager.disconnect_viewer(device_id, viewer_id, websocket)

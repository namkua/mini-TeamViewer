import React, { useRef, useEffect, useCallback } from "react";
import {
  createMouseMovePacket,
  createMouseClickPacket,
  createMouseScrollPacket,
  createKeyEventPacket,
} from "../utils/protocol";

const MOUSE_BUTTON_MAP = { 0: "left", 1: "middle", 2: "right" };

export default function RemoteViewport({
  transportMode,
  remoteStream,
  lastFrameBlob,
  onSendControl,
  onFrameRendered,
  onResolutionDetected,
  isHostOnline,
  isLocalActive,
}) {
  const containerRef = useRef(null);
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const throttleTimerRef = useRef(null);

  const canControl = isHostOnline && !isLocalActive && transportMode !== "connecting";

  useEffect(() => {
    return () => {
      if (throttleTimerRef.current) {
        clearTimeout(throttleTimerRef.current);
        throttleTimerRef.current = null;
      }
    };
  }, []);

  // Tự động focus khung điều khiển khi sẵn sàng để gõ phím ngay cả sau khi chuyển chế độ
  useEffect(() => {
    if (canControl) {
      containerRef.current?.focus();
    }
  }, [canControl, transportMode]);

  // Gắn non-passive wheel listener để preventDefault() không gây warning trên Chrome/Safari
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const handleNativeWheel = (e) => {
      if (!canControl) return;
      e.preventDefault();
      onSendControl(createMouseScrollPacket(e.deltaX, e.deltaY), "control");
    };
    el.addEventListener("wheel", handleNativeWheel, { passive: false });
    return () => el.removeEventListener("wheel", handleNativeWheel);
  }, [canControl, onSendControl]);

  // 1A. Chế độ WebRTC: Gắn MediaStream vào thẻ <video>
  useEffect(() => {
    const videoEl = videoRef.current;
    if (transportMode !== "webrtc" || !videoEl) return;

    videoEl.srcObject = remoteStream || null;
    if (remoteStream) {
      videoEl.play().catch(() => {});
    }

    return () => {
      if (videoEl) {
        videoEl.srcObject = null;
      }
    };
  }, [transportMode, remoteStream]);

  // 1B. Chế độ WebSocket: Render frame ảnh nhị phân JPEG lên <canvas>
  useEffect(() => {
    if (transportMode !== "websocket" || !lastFrameBlob) return;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");

    let cancelled = false;
    createImageBitmap(lastFrameBlob)
      .then((bitmap) => {
        if (cancelled) {
          bitmap.close();
          return;
        }
        if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
          canvas.width = bitmap.width;
          canvas.height = bitmap.height;
          if (onResolutionDetected) {
            onResolutionDetected(`${bitmap.width}x${bitmap.height}`);
          }
        }
        ctx.drawImage(bitmap, 0, 0);
        bitmap.close();
        if (onFrameRendered) {
          onFrameRendered(lastFrameBlob.size);
        }
      })
      .catch(() => {
        if (cancelled) return;
        const img = new Image();
        const objectUrl = URL.createObjectURL(lastFrameBlob);
        img.src = objectUrl;
        img.onload = () => {
          if (!cancelled) {
            if (canvas.width !== img.width || canvas.height !== img.height) {
              canvas.width = img.width;
              canvas.height = img.height;
              if (onResolutionDetected) onResolutionDetected(`${img.width}x${img.height}`);
            }
            ctx.drawImage(img, 0, 0);
            if (onFrameRendered) onFrameRendered(lastFrameBlob.size);
          }
          URL.revokeObjectURL(objectUrl);
        };
        img.onerror = () => URL.revokeObjectURL(objectUrl);
      });

    return () => {
      cancelled = true;
    };
  }, [transportMode, lastFrameBlob, onFrameRendered, onResolutionDetected]);

  // 2. Tính toán tọa độ chuẩn hóa (0.0 -> 1.0) theo vùng hiển thị thực của Video hoặc Canvas
  const getNormalizedCoordinates = useCallback((e) => {
    const activeEl = transportMode === "webrtc" ? videoRef.current : canvasRef.current;
    if (!activeEl) return { x: 0, y: 0 };

    const rect = activeEl.getBoundingClientRect();
    if (!rect.width || !rect.height) return { x: 0, y: 0 };

    let renderLeft = rect.left;
    let renderTop = rect.top;
    let renderWidth = rect.width;
    let renderHeight = rect.height;

    // Nếu thẻ <video> có viền đen (letterbox), tính đúng vùng pixel thực
    if (transportMode === "webrtc" && activeEl.videoWidth > 0 && activeEl.videoHeight > 0) {
      const scale = Math.min(rect.width / activeEl.videoWidth, rect.height / activeEl.videoHeight);
      renderWidth = activeEl.videoWidth * scale;
      renderHeight = activeEl.videoHeight * scale;
      renderLeft = rect.left + (rect.width - renderWidth) / 2;
      renderTop = rect.top + (rect.height - renderHeight) / 2;
    }

    const x_ratio = (e.clientX - renderLeft) / renderWidth;
    const y_ratio = (e.clientY - renderTop) / renderHeight;

    return {
      x: Math.max(0, Math.min(1, x_ratio)),
      y: Math.max(0, Math.min(1, y_ratio)),
    };
  }, [transportMode]);

  // 3. Di chuyển chuột (Throttle ~16ms -> đẩy qua DataChannel 'mouse' khi dùng WebRTC)
  const handleMouseMove = (e) => {
    if (!canControl) return;
    if (throttleTimerRef.current) return;

    const { x, y } = getNormalizedCoordinates(e);
    onSendControl(createMouseMovePacket(x, y), "mouse");

    throttleTimerRef.current = setTimeout(() => {
      throttleTimerRef.current = null;
    }, 16);
  };

  // 4. Nhấn / Thả chuột (đẩy qua DataChannel 'control' khi dùng WebRTC)
  const handleMouseDown = (e) => {
    if (!canControl) return;
    containerRef.current?.focus();
    const btn = MOUSE_BUTTON_MAP[e.button] || "left";
    onSendControl(createMouseClickPacket(btn, "down"), "control");
  };

  const handleMouseUp = (e) => {
    if (!canControl) return;
    const btn = MOUSE_BUTTON_MAP[e.button] || "left";
    onSendControl(createMouseClickPacket(btn, "up"), "control");
  };

  // 5. Bàn phím
  const handleKeyDown = (e) => {
    if (!canControl) return;
    if (["F5", "F12"].includes(e.key)) return;
    e.preventDefault();
    onSendControl(createKeyEventPacket(e.key, "down"), "control");
  };

  const handleKeyUp = (e) => {
    if (!canControl) return;
    if (["F5", "F12"].includes(e.key)) return;
    e.preventDefault();
    onSendControl(createKeyEventPacket(e.key, "up"), "control");
  };

  const handleVideoMetadata = () => {
    const videoEl = videoRef.current;
    if (videoEl && videoEl.videoWidth && videoEl.videoHeight && onResolutionDetected) {
      onResolutionDetected(`${videoEl.videoWidth}x${videoEl.videoHeight}`);
    }
  };

  const sharedMediaStyle = {
    maxWidth: "100%",
    maxHeight: "100%",
    objectFit: "contain",
    boxShadow: "0 10px 30px rgba(0, 0, 0, 0.8)",
    cursor: !canControl ? "not-allowed" : "crosshair",
  };

  return (
    <div
      ref={containerRef}
      tabIndex={0}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      style={{
        flex: 1,
        width: "100%",
        height: "calc(100vh - 48px)",
        background: "#090d16",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
        position: "relative",
        outline: "none",
      }}
    >
      {transportMode === "webrtc" && (
        <video
          ref={videoRef}
          autoPlay
          playsInline
          muted
          onLoadedMetadata={handleVideoMetadata}
          onResize={handleVideoMetadata}
          onMouseMove={handleMouseMove}
          onMouseDown={handleMouseDown}
          onMouseUp={handleMouseUp}
          onContextMenu={(e) => e.preventDefault()}
          style={sharedMediaStyle}
        />
      )}

      {transportMode === "websocket" && (
        <canvas
          ref={canvasRef}
          onMouseMove={handleMouseMove}
          onMouseDown={handleMouseDown}
          onMouseUp={handleMouseUp}
          onContextMenu={(e) => e.preventDefault()}
          style={sharedMediaStyle}
        />
      )}

      {isLocalActive && (
        <div style={{
          position: "absolute",
          top: 16,
          background: "rgba(245, 158, 11, 0.95)",
          color: "#0f172a",
          padding: "8px 18px",
          borderRadius: 24,
          fontWeight: 600,
          fontSize: 13,
          boxShadow: "0 8px 24px rgba(0, 0, 0, 0.5)",
          display: "flex",
          alignItems: "center",
          gap: 8,
          zIndex: 50,
          pointerEvents: "none",
          animation: "pulse-subtle 1.5s infinite",
        }}>
          <span>Người ngồi máy thật đang thao tác — Đang ưu tiên máy tính</span>
        </div>
      )}

      {isHostOnline && transportMode === "connecting" && (
        <div style={{
          position: "absolute",
          background: "rgba(15, 23, 42, 0.88)",
          padding: "16px 24px",
          borderRadius: 12,
          border: "1px solid #38bdf8",
          color: "#bae6fd",
          textAlign: "center",
          pointerEvents: "none",
        }}>
          <h3 style={{ fontSize: 15, fontWeight: 700, marginBottom: 4 }}>
            Đang thiết lập kết nối WebRTC P2P...
          </h3>
          <p style={{ fontSize: 12, color: "#94a3b8" }}>
            Tự động chuyển sang WebSocket Relay sau 10s nếu mạng chặn UDP.
          </p>
        </div>
      )}

      {!isHostOnline && (
        <div style={{
          position: "absolute",
          background: "rgba(15, 23, 42, 0.85)",
          padding: "16px 24px",
          borderRadius: 12,
          border: "1px solid #ef4444",
          color: "#fca5a5",
          textAlign: "center",
        }}>
          <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 4 }}>Host Agent Chưa Sẵn Sàng</h3>
          <p style={{ fontSize: 13, color: "#94a3b8" }}>
            Đang chờ máy bị điều khiển khởi động phần mềm kết nối...
          </p>
        </div>
      )}
    </div>
  );
}

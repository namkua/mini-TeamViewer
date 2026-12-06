import React, { useState, useEffect, useRef } from "react";
import { ArrowLeftRight, Maximize, Minimize, Power } from "lucide-react";

const TRANSPORT_BADGES = {
  webrtc: {
    label: "🟢 WebRTC P2P (UDP)",
    bg: "rgba(34, 197, 94, 0.16)",
    border: "rgba(34, 197, 94, 0.4)",
    color: "#4ade80",
  },
  websocket: {
    label: "🟡 WebSocket Relay (TCP)",
    bg: "rgba(234, 179, 8, 0.16)",
    border: "rgba(234, 179, 8, 0.4)",
    color: "#facc15",
  },
  connecting: {
    label: "🔵 Đang nối WebRTC...",
    bg: "rgba(56, 189, 248, 0.16)",
    border: "rgba(56, 189, 248, 0.4)",
    color: "#38bdf8",
  },
};

export default function ControlHeader({
  deviceId,
  isHostOnline,
  transportMode = "connecting",
  webrtcSupported = true,
  webrtcFallbackReason = null,
  onSwitchMode,
  onDisconnect,
  onUpdateConfig,
  showHUD,
  setShowHUD
}) {
  const [showSettings, setShowSettings] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(Boolean(document.fullscreenElement));
  const [fps, setFps] = useState(30);
  const [quality, setQuality] = useState(60);
  const settingsRef = useRef(null);

  useEffect(() => {
    const handleFullscreenChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", handleFullscreenChange);
  }, []);

  useEffect(() => {
    if (!showSettings) return;
    const handleOutsideClick = (e) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target)) {
        setShowSettings(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [showSettings]);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => { });
    } else {
      document.exitFullscreen().catch(() => { });
    }
  };

  const handleApplyConfig = (newFps, newQuality) => {
    setFps(newFps);
    setQuality(newQuality);
    onUpdateConfig(newFps, newQuality);
  };

  const badge = TRANSPORT_BADGES[transportMode] || TRANSPORT_BADGES.connecting;
  const isWebRTCOrConnecting = transportMode === "webrtc" || transportMode === "connecting";
  const nextMode = isWebRTCOrConnecting ? "websocket" : "webrtc";
  const canSwitchMode = isWebRTCOrConnecting || (webrtcSupported && isHostOnline);

  return (
    <header style={{
      height: 48,
      background: "#0f172a",
      borderBottom: "1px solid #1e293b",
      display: "flex",
      alignItems: "center",
      justifyContent: "space-between",
      padding: "0 16px",
      zIndex: 40,
      position: "relative"
    }}>
      {/* Cụm thông tin máy & Badge chế độ mạng */}
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600, fontSize: 14 }}>
          <span>Device: {deviceId}</span>
        </div>

        <div style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          fontSize: 12,
          padding: "3px 8px",
          borderRadius: 12,
          background: isHostOnline ? "rgba(34, 197, 94, 0.15)" : "rgba(239, 68, 68, 0.15)",
          color: isHostOnline ? "#4ade80" : "#f87171"
        }}>
          <span style={{
            width: 8,
            height: 8,
            borderRadius: "50%",
            background: isHostOnline ? "#22c55e" : "#ef4444"
          }} />
          {isHostOnline ? "Host Online" : "Mất tín hiệu Host"}
        </div>

        <div
          title={transportMode === "websocket" && webrtcFallbackReason ? webrtcFallbackReason : badge.label}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            fontSize: 12,
            fontWeight: 600,
            padding: "3px 10px",
            borderRadius: 12,
            background: badge.bg,
            border: `1px solid ${badge.border}`,
            color: badge.color
          }}
        >
          <span>{badge.label}</span>
        </div>
      </div>

      {/* Cụm công cụ */}
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        {/* Nút Chuyển chế độ WebRTC ⇄ WebSocket */}
        <button
          onClick={() => onSwitchMode && onSwitchMode(nextMode)}
          disabled={!canSwitchMode}
          title={
            !webrtcSupported && !isWebRTCOrConnecting
              ? "Host chưa hỗ trợ WebRTC (thiếu aiortc/av hoặc bật --no-webrtc)"
              : transportMode === "connecting"
                ? "Hủy chờ WebRTC và chuyển ngay sang WebSocket Relay (TCP)"
                : isWebRTCOrConnecting
                  ? "Chuyển sang WebSocket Relay (TCP) để so sánh"
                  : "Chuyển sang WebRTC P2P (UDP)"
          }
          style={{
            background: "#1e293b",
            color: !canSwitchMode ? "#64748b" : "#e2e8f0",
            border: "1px solid #334155",
            borderRadius: 6,
            padding: "5px 10px",
            fontSize: 12,
            fontWeight: 600,
            display: "flex",
            alignItems: "center",
            gap: 6,
            cursor: !canSwitchMode ? "not-allowed" : "pointer",
            opacity: !canSwitchMode ? 0.6 : 1
          }}
        >
          <ArrowLeftRight size={13} />
          <span>{isWebRTCOrConnecting ? "WebRTC ⇄ WebSocket" : "WebSocket ⇄ WebRTC"}</span>
        </button>

        {/* Toggle HUD Button */}
        <button
          onClick={() => setShowHUD(!showHUD)}
          title="Bật/Tắt HUD thông số mạng"
          style={{
            background: showHUD ? "#1e293b" : "transparent",
            color: showHUD ? "#38bdf8" : "#94a3b8",
            border: "1px solid #334155",
            borderRadius: 6,
            padding: "5px 10px",
            fontSize: 12,
            display: "flex",
            alignItems: "center",
            gap: 6
          }}
        >
          HUD Stats
        </button>

        {/* Settings Button */}
        <div ref={settingsRef} style={{ position: "relative" }}>
          <button
            onClick={() => setShowSettings(!showSettings)}
            title="Cài đặt chất lượng truyền tải"
            style={{
              background: showSettings ? "#1e293b" : "transparent",
              color: "#94a3b8",
              border: "1px solid #334155",
              borderRadius: 6,
              padding: "5px 10px",
              fontSize: 12,
              display: "flex",
              alignItems: "center",
              gap: 6
            }}
          >
            Chất lượng
          </button>

          {/* Settings Dropdown */}
          {showSettings && (
            <div style={{
              position: "absolute",
              right: 0,
              top: 38,
              background: "#0f172a",
              border: "1px solid #334155",
              borderRadius: 10,
              padding: 16,
              width: 260,
              boxShadow: "0 10px 25px rgba(0,0,0,0.5)",
              zIndex: 60
            }}>
              <h4 style={{ fontSize: 13, marginBottom: 12, color: "#f8fafc" }}>Tùy chỉnh mạng & hình ảnh</h4>

              <div style={{ marginBottom: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "#94a3b8", marginBottom: 4 }}>
                  <span>Tốc độ khung hình (FPS):</span>
                  <span style={{ color: "#38bdf8", fontWeight: 600 }}>{fps} fps</span>
                </div>
                <input
                  type="range"
                  min="10"
                  max="60"
                  step="5"
                  value={fps}
                  onChange={(e) => handleApplyConfig(Number(e.target.value), quality)}
                  style={{ width: "100%", accentColor: "#38bdf8" }}
                />
              </div>

              <div>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "#94a3b8", marginBottom: 4 }}>
                  <span>Chất lượng JPEG{transportMode === "webrtc" ? " (WebSocket)" : ""}:</span>
                  <span style={{ color: "#38bdf8", fontWeight: 600 }}>{quality}%</span>
                </div>
                <input
                  type="range"
                  min="20"
                  max="90"
                  step="10"
                  value={quality}
                  onChange={(e) => handleApplyConfig(fps, Number(e.target.value))}
                  style={{ width: "100%", accentColor: "#38bdf8" }}
                />
              </div>
            </div>
          )}
        </div>

        {/* Fullscreen Button */}
        <button
          onClick={toggleFullscreen}
          title="Toàn màn hình"
          style={{
            background: "transparent",
            color: "#94a3b8",
            border: "1px solid #334155",
            borderRadius: 6,
            padding: "5px 10px",
            fontSize: 12,
            display: "flex",
            alignItems: "center",
            cursor: "pointer"
          }}
        >
          {isFullscreen ? <Minimize size={14} /> : <Maximize size={14} />}
        </button>

        {/* Disconnect Button */}
        <button
          onClick={onDisconnect}
          title="Ngắt kết nối"
          style={{
            background: "rgba(239, 68, 68, 0.2)",
            color: "#ef4444",
            border: "1px solid rgba(239, 68, 68, 0.4)",
            borderRadius: 6,
            padding: "5px 12px",
            fontSize: 12,
            fontWeight: 600,
            display: "flex",
            alignItems: "center",
            gap: 6,
            cursor: "pointer"
          }}
        >
          <Power size={14} /> Ngắt kết nối
        </button>
      </div>
    </header>
  );
}

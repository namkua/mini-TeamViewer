import { useState, useEffect, useRef, useCallback } from "react";
import {
  createPingPacket,
  createConfigPacket,
  createWebRTCOfferPacket,
  createWebRTCIcePacket,
  createSwitchTransportPacket,
} from "../utils/protocol";
import {
  INITIAL_WEBRTC_PREV_STATS,
  parseWebRTCStats,
} from "../utils/webrtcStats";

const WEBRTC_FALLBACK_TIMEOUT_MS = 10000;
const ICE_SERVERS = [{ urls: "stun:stun.l.google.com:19302" }];

export default function useRemoteTransport() {
  const [session, setSession] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  const [isHostOnline, setIsHostOnline] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [isLocalActive, setIsLocalActive] = useState(false);

  const [transportMode, setTransportMode] = useState("connecting"); // "connecting" | "webrtc" | "websocket"
  const [webrtcSupported, setWebrtcSupported] = useState(true);
  const [webrtcFallbackReason, setWebrtcFallbackReason] = useState(null);

  const [remoteStream, setRemoteStream] = useState(null);
  const [lastFrameBlob, setLastFrameBlob] = useState(null);
  const [resolution, setResolution] = useState(null);

  // Network telemetry
  const [ping, setPing] = useState(null);
  const [fps, setFps] = useState(0);
  const [bandwidthKbps, setBandwidthKbps] = useState(0);
  const [iceConnectionType, setIceConnectionType] = useState(null);
  const [videoCodec, setVideoCodec] = useState(null);

  const wsRef = useRef(null);
  const pcRef = useRef(null);
  const mouseChannelRef = useRef(null);
  const controlChannelRef = useRef(null);
  const pendingRemoteIceRef = useRef([]);

  const isConnectedRef = useRef(false);
  const transportModeRef = useRef("connecting");
  const webrtcSupportedRef = useRef(true);
  const manualWebSocketRef = useRef(false);
  const hasIceRttRef = useRef(false);

  const pingIntervalRef = useRef(null);
  const localActiveTimerRef = useRef(null);
  const fallbackTimerRef = useRef(null);
  const disconnectGraceTimerRef = useRef(null);
  const capabilitiesWaitTimerRef = useRef(null);
  const reconnectTimerRef = useRef(null);

  const lastPongTimeRef = useRef(Date.now());
  const isManualDisconnectRef = useRef(false);
  const sessionRef = useRef(null);
  const connectRef = useRef(null);
  const statsCounterRef = useRef({ frames: 0, bytes: 0, lastCheckTime: Date.now() });
  const webrtcPrevStatsRef = useRef(INITIAL_WEBRTC_PREV_STATS);

  const updateTransportMode = useCallback((mode) => {
    transportModeRef.current = mode;
    setTransportMode(mode);
  }, []);

  const clearWebRTCTimers = useCallback(() => {
    if (fallbackTimerRef.current) {
      clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
    if (disconnectGraceTimerRef.current) {
      clearTimeout(disconnectGraceTimerRef.current);
      disconnectGraceTimerRef.current = null;
    }
    if (capabilitiesWaitTimerRef.current) {
      clearTimeout(capabilitiesWaitTimerRef.current);
      capabilitiesWaitTimerRef.current = null;
    }
  }, []);

  const closePeerConnection = useCallback(() => {
    clearWebRTCTimers();
    pendingRemoteIceRef.current = [];
    hasIceRttRef.current = false;

    if (mouseChannelRef.current) {
      try { mouseChannelRef.current.close(); } catch { /* noop */ }
      mouseChannelRef.current = null;
    }
    if (controlChannelRef.current) {
      try { controlChannelRef.current.close(); } catch { /* noop */ }
      controlChannelRef.current = null;
    }
    if (pcRef.current) {
      const oldPc = pcRef.current;
      pcRef.current = null;
      oldPc.onicecandidate = null;
      oldPc.ontrack = null;
      oldPc.onconnectionstatechange = null;
      try { oldPc.close(); } catch { /* noop */ }
    }

    setRemoteStream(null);
    setIceConnectionType(null);
    setVideoCodec(null);
    webrtcPrevStatsRef.current = INITIAL_WEBRTC_PREV_STATS;
  }, [clearWebRTCTimers]);

  const sendOverWebSocket = useCallback((payloadStr) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(payloadStr);
    }
  }, []);

  const triggerLocalInputNotice = useCallback(() => {
    setIsLocalActive(true);
    if (localActiveTimerRef.current) {
      clearTimeout(localActiveTimerRef.current);
    }
    localActiveTimerRef.current = setTimeout(() => {
      setIsLocalActive(false);
    }, 2000);
  }, []);

  // Xử lý chung cho gói PONG & LOCAL_INPUT_ACTIVE từ cả DataChannel lẫn WebSocket
  const handleCommonControlPacket = useCallback((data) => {
    if (data.type === "PONG") {
      lastPongTimeRef.current = Date.now();
      // Ở WebRTC mode, ưu tiên RTT chuẩn từ pc.getStats() (chỉ dùng PONG làm fallback khi chưa có ICE RTT)
      if (
        typeof data.timestamp === "number" &&
        (transportModeRef.current !== "webrtc" || !hasIceRttRef.current)
      ) {
        setPing(Math.max(0, Date.now() - data.timestamp));
      }
      return true;
    }
    if (data.type === "LOCAL_INPUT_ACTIVE") {
      triggerLocalInputNotice();
      return true;
    }
    return false;
  }, [triggerLocalInputNotice]);

  const fallbackToWebSocket = useCallback((reason = null) => {
    closePeerConnection();
    updateTransportMode("websocket");
    setWebrtcFallbackReason(reason);
    statsCounterRef.current = { frames: 0, bytes: 0, lastCheckTime: Date.now() };
    sendOverWebSocket(createSwitchTransportPacket("websocket"));
  }, [closePeerConnection, sendOverWebSocket, updateTransportMode]);

  const startWebRTC = useCallback(async () => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;

    if (typeof window.RTCPeerConnection === "undefined") {
      webrtcSupportedRef.current = false;
      setWebrtcSupported(false);
      fallbackToWebSocket("Trình duyệt không hỗ trợ WebRTC");
      return;
    }

    closePeerConnection();
    manualWebSocketRef.current = false;
    setWebrtcFallbackReason(null);
    updateTransportMode("connecting");

    const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
    pcRef.current = pc;

    // 1. Tạo 2 DataChannels trước khi createOffer
    const mouseChannel = pc.createDataChannel("mouse", {
      ordered: false,
      maxRetransmits: 0,
    });
    const controlChannel = pc.createDataChannel("control", {
      ordered: true,
    });
    mouseChannelRef.current = mouseChannel;
    controlChannelRef.current = controlChannel;

    controlChannel.onmessage = (evt) => {
      if (pcRef.current !== pc) return;
      try {
        handleCommonControlPacket(JSON.parse(evt.data));
      } catch {
        // Bỏ qua gói không phải JSON
      }
    };

    // 2. Đăng ký nhận video stream từ Host
    pc.addTransceiver("video", { direction: "recvonly" });

    pc.ontrack = (event) => {
      if (pcRef.current !== pc) return;
      const stream =
        event.streams && event.streams[0]
          ? event.streams[0]
          : new MediaStream([event.track]);
      setRemoteStream(stream);
    };

    pc.onicecandidate = (event) => {
      if (pcRef.current !== pc || !event.candidate) return;
      const candPayload = event.candidate.toJSON
        ? event.candidate.toJSON()
        : {
            candidate: event.candidate.candidate,
            sdpMid: event.candidate.sdpMid,
            sdpMLineIndex: event.candidate.sdpMLineIndex,
          };
      sendOverWebSocket(createWebRTCIcePacket(candPayload));
    };

    // 3. Bộ đếm 10 giây fallback mượt sang WebSocket TCP
    fallbackTimerRef.current = setTimeout(() => {
      if (pcRef.current === pc && pc.connectionState !== "connected") {
        fallbackToWebSocket("Hết thời gian chờ WebRTC (10s) — tự động chuyển WebSocket Relay");
      }
    }, WEBRTC_FALLBACK_TIMEOUT_MS);

    pc.onconnectionstatechange = () => {
      if (pcRef.current !== pc) return;
      const state = pc.connectionState;
      if (state === "connected") {
        clearWebRTCTimers();
        updateTransportMode("webrtc");
        setLastFrameBlob(null);
        setWebrtcFallbackReason(null);
        sendOverWebSocket(createSwitchTransportPacket("webrtc"));
      } else if (state === "failed") {
        fallbackToWebSocket("Kết nối WebRTC P2P thất bại");
      } else if (state === "disconnected") {
        if (disconnectGraceTimerRef.current) clearTimeout(disconnectGraceTimerRef.current);
        disconnectGraceTimerRef.current = setTimeout(() => {
          if (pcRef.current === pc && pc.connectionState !== "connected") {
            fallbackToWebSocket("Kết nối WebRTC bị gián đoạn");
          }
        }, 2000);
      }
    };

    try {
      const offer = await pc.createOffer();
      if (pcRef.current !== pc) return;
      await pc.setLocalDescription(offer);
      if (pcRef.current !== pc) return;

      sendOverWebSocket(
        createWebRTCOfferPacket(pc.localDescription.sdp, pc.localDescription.type)
      );
    } catch (err) {
      if (pcRef.current === pc) {
        fallbackToWebSocket(`Lỗi khởi tạo WebRTC: ${err.message}`);
      }
    }
  }, [
    clearWebRTCTimers,
    closePeerConnection,
    fallbackToWebSocket,
    handleCommonControlPacket,
    sendOverWebSocket,
    updateTransportMode,
  ]);

  const scheduleAutoWebRTC = useCallback(() => {
    if (capabilitiesWaitTimerRef.current) {
      clearTimeout(capabilitiesWaitTimerRef.current);
    }
    capabilitiesWaitTimerRef.current = setTimeout(() => {
      capabilitiesWaitTimerRef.current = null;
      if (
        !manualWebSocketRef.current &&
        webrtcSupportedRef.current &&
        transportModeRef.current === "connecting"
      ) {
        startWebRTC();
      }
    }, 300);
  }, [startWebRTC]);

  const disconnect = useCallback(() => {
    if (pingIntervalRef.current) {
      clearInterval(pingIntervalRef.current);
      pingIntervalRef.current = null;
    }
    if (localActiveTimerRef.current) {
      clearTimeout(localActiveTimerRef.current);
      localActiveTimerRef.current = null;
    }
    closePeerConnection();
    if (wsRef.current) {
      const oldWs = wsRef.current;
      wsRef.current = null;
      oldWs.onopen = null;
      oldWs.onmessage = null;
      oldWs.onerror = null;
      oldWs.onclose = null;
      oldWs.close();
    }
    isConnectedRef.current = false;
    setIsConnected(false);
    setIsLoading(false);
    setIsLocalActive(false);
    setLastFrameBlob(null);
    setPing(null);
    setFps(0);
    setBandwidthKbps(0);
    setResolution(null);
    setWebrtcFallbackReason(null);
    updateTransportMode("connecting");
  }, [closePeerConnection, updateTransportMode]);

  const manualDisconnect = useCallback(() => {
    isManualDisconnectRef.current = true;
    sessionRef.current = null;
    manualWebSocketRef.current = false;
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    setReconnecting(false);
    disconnect();
  }, [disconnect]);

  const scheduleReconnect = useCallback(() => {
    if (pingIntervalRef.current) {
      clearInterval(pingIntervalRef.current);
      pingIntervalRef.current = null;
    }
    setReconnecting(true);
    setPing(null);
    closePeerConnection();
    if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
    reconnectTimerRef.current = setTimeout(() => {
      if (sessionRef.current && !isManualDisconnectRef.current && connectRef.current) {
        connectRef.current(sessionRef.current, true);
      }
    }, 3000);
  }, [closePeerConnection]);

  const connect = useCallback(async ({ serverUrl, deviceId, pin }, isRetry = false) => {
    if (!isRetry) {
      setIsLoading(true);
      setErrorMsg("");
      manualWebSocketRef.current = false;
    }
    isManualDisconnectRef.current = false;
    sessionRef.current = { serverUrl, deviceId, pin };

    try {
      const verifyRes = await fetch(`${serverUrl}/api/v1/session/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device_id: deviceId, pin }),
      });

      if (!verifyRes.ok) {
        throw new Error("Không thể liên lạc với máy chủ Relay.");
      }

      const verifyData = await verifyRes.json();
      if (!verifyData.valid) {
        setErrorMsg(verifyData.message || "Mã thiết bị hoặc mã PIN không hợp lệ.");
        setIsLoading(false);
        setReconnecting(false);
        if (isRetry) manualDisconnect();
        return;
      }

      // Đóng WebSocket cũ (nếu còn) trước khi mở kết nối mới
      if (wsRef.current) {
        const oldWs = wsRef.current;
        wsRef.current = null;
        oldWs.onopen = null;
        oldWs.onmessage = null;
        oldWs.onerror = null;
        oldWs.onclose = null;
        try { oldWs.close(); } catch { /* noop */ }
      }

      const wsProtocol = serverUrl.startsWith("https") ? "wss" : "ws";
      const hostPart = serverUrl.replace(/^https?:\/\//, "");
      const wsUrl = `${wsProtocol}://${hostPart}/ws/viewer/${deviceId}?pin=${encodeURIComponent(pin)}`;

      const ws = new WebSocket(wsUrl);
      ws.binaryType = "blob";
      wsRef.current = ws;

      ws.onopen = () => {
        if (wsRef.current !== ws) return;
        isConnectedRef.current = true;
        setIsConnected(true);
        setIsLoading(false);
        setReconnecting(false);
        setSession({ serverUrl, deviceId, pin });
        setIsHostOnline(verifyData.is_online);
        lastPongTimeRef.current = Date.now();
        webrtcSupportedRef.current = true;
        setWebrtcSupported(true);

        ws.send(JSON.stringify({ type: "VIEWER_JOINED" }));
        ws.send(createConfigPacket(30, 60, null));

        if (manualWebSocketRef.current) {
          fallbackToWebSocket("Chuyển thủ công sang WebSocket Relay (TCP)");
        } else {
          updateTransportMode("connecting");
          if (verifyData.is_online) {
            scheduleAutoWebRTC();
          }
        }

        if (pingIntervalRef.current) clearInterval(pingIntervalRef.current);
        pingIntervalRef.current = setInterval(() => {
          if (wsRef.current !== ws) return;
          if (Date.now() - lastPongTimeRef.current > 5500) {
            setPing(null);
          }
          const pingPacket = createPingPacket();
          if (
            transportModeRef.current === "webrtc" &&
            controlChannelRef.current &&
            controlChannelRef.current.readyState === "open"
          ) {
            controlChannelRef.current.send(pingPacket);
          } else if (ws.readyState === WebSocket.OPEN) {
            ws.send(pingPacket);
          }
        }, 2500);
      };

      ws.onmessage = async (event) => {
        if (wsRef.current !== ws) return;
        if (event.data instanceof Blob) {
          if (transportModeRef.current !== "webrtc") {
            setLastFrameBlob(event.data);
            statsCounterRef.current.bytes += event.data.size;
          }
          return;
        }
        if (typeof event.data !== "string") return;

        try {
          const data = JSON.parse(event.data);
          if (handleCommonControlPacket(data)) return;

          const pktType = data.type;
          if (pktType === "HOST_STATUS") {
            const online = data.status === "online";
            setIsHostOnline(online);
            if (!online) {
              closePeerConnection();
              if (!manualWebSocketRef.current) {
                updateTransportMode("connecting");
              }
            } else if (manualWebSocketRef.current) {
              fallbackToWebSocket("Chuyển thủ công sang WebSocket Relay (TCP)");
            } else if (webrtcSupportedRef.current && !pcRef.current) {
              scheduleAutoWebRTC();
            }
          } else if (pktType === "CAPABILITIES") {
            if (capabilitiesWaitTimerRef.current) {
              clearTimeout(capabilitiesWaitTimerRef.current);
              capabilitiesWaitTimerRef.current = null;
            }
            const supported =
              Boolean(data.webrtc_supported) && typeof window.RTCPeerConnection !== "undefined";
            webrtcSupportedRef.current = supported;
            setWebrtcSupported(supported);

            if (!supported) {
              fallbackToWebSocket(
                data.reason || "Host Agent chưa hỗ trợ WebRTC (thiếu aiortc/av hoặc --no-webrtc)"
              );
            } else if (manualWebSocketRef.current) {
              fallbackToWebSocket("Chuyển thủ công sang WebSocket Relay (TCP)");
            } else if (!pcRef.current) {
              startWebRTC();
            }
          } else if (pktType === "WEBRTC_ANSWER") {
            const pc = pcRef.current;
            if (!pc || pc.signalingState !== "have-local-offer") return;
            await pc.setRemoteDescription({
              type: data.sdp_type || "answer",
              sdp: data.sdp,
            });
            if (pendingRemoteIceRef.current.length > 0) {
              const queued = [...pendingRemoteIceRef.current];
              pendingRemoteIceRef.current = [];
              for (const cand of queued) {
                try {
                  await pc.addIceCandidate(cand);
                } catch {
                  // Bỏ qua candidate lỗi
                }
              }
            }
          } else if (pktType === "WEBRTC_ICE") {
            const pc = pcRef.current;
            if (!pc || !data.candidate) return;
            if (!pc.remoteDescription) {
              pendingRemoteIceRef.current.push(data.candidate);
            } else {
              try {
                await pc.addIceCandidate(data.candidate);
              } catch {
                // Bỏ qua candidate lỗi
              }
            }
          }
        } catch (e) {
          console.warn("Lỗi phân tích JSON từ server:", e);
        }
      };

      ws.onerror = () => {
        if (wsRef.current !== ws) return;
        console.warn("Lỗi kết nối Socket tới Relay Server.");
      };

      ws.onclose = (event) => {
        if (wsRef.current !== ws) return;
        if (event.code === 4003) {
          setErrorMsg("Xác thực thất bại (Sai mã PIN).");
          manualDisconnect();
          return;
        }
        if (!isManualDisconnectRef.current && sessionRef.current) {
          scheduleReconnect();
          return;
        }
        disconnect();
      };
    } catch (err) {
      if (isRetry || (!isManualDisconnectRef.current && isConnectedRef.current)) {
        scheduleReconnect();
      } else {
        setErrorMsg(err.message || "Không thể kết nối tới server.");
        setReconnecting(false);
        setIsLoading(false);
        disconnect();
      }
    }
  }, [
    closePeerConnection,
    disconnect,
    fallbackToWebSocket,
    handleCommonControlPacket,
    manualDisconnect,
    scheduleAutoWebRTC,
    scheduleReconnect,
    startWebRTC,
    updateTransportMode,
  ]);

  connectRef.current = connect;

  const switchMode = useCallback((targetMode) => {
    if (targetMode === "websocket") {
      manualWebSocketRef.current = true;
      fallbackToWebSocket("Chuyển thủ công sang WebSocket Relay (TCP)");
    } else if (targetMode === "webrtc") {
      if (!webrtcSupportedRef.current || !isHostOnline) return;
      manualWebSocketRef.current = false;
      startWebRTC();
    }
  }, [fallbackToWebSocket, isHostOnline, startWebRTC]);

  const sendControl = useCallback((jsonString, channelType = "control") => {
    if (transportModeRef.current === "webrtc") {
      const targetChannel =
        channelType === "mouse" ? mouseChannelRef.current : controlChannelRef.current;
      if (targetChannel && targetChannel.readyState === "open") {
        targetChannel.send(jsonString);
        return;
      }
      if (controlChannelRef.current && controlChannelRef.current.readyState === "open") {
        controlChannelRef.current.send(jsonString);
        return;
      }
    }
    sendOverWebSocket(jsonString);
  }, [sendOverWebSocket]);

  const updateConfig = useCallback((targetFps, quality) => {
    sendControl(createConfigPacket(targetFps, quality, null), "control");
  }, [sendControl]);

  const handleFrameRendered = useCallback(() => {
    statsCounterRef.current.frames += 1;
  }, []);

  // Poll thống kê mạng mỗi giây: pc.getStats() cho WebRTC P2P và counter cho WebSocket Relay
  useEffect(() => {
    if (!isConnected) return;

    const interval = setInterval(async () => {
      if (transportModeRef.current === "webrtc" && pcRef.current) {
        try {
          const stats = await pcRef.current.getStats();
          const parsed = parseWebRTCStats(stats, webrtcPrevStatsRef.current);
          webrtcPrevStatsRef.current = parsed.nextPrevStats;

          if (parsed.fps !== null) setFps(parsed.fps);
          if (parsed.bandwidthKbps !== null) setBandwidthKbps(parsed.bandwidthKbps);
          if (parsed.resolution) setResolution(parsed.resolution);
          if (parsed.videoCodec) setVideoCodec(parsed.videoCodec);
          if (parsed.iceConnectionType) setIceConnectionType(parsed.iceConnectionType);
          if (parsed.rttMs !== null) {
            hasIceRttRef.current = true;
            setPing(parsed.rttMs);
          }
        } catch {
          // Bỏ qua nếu pc đang đóng
        }
        return;
      }

      const now = Date.now();
      const elapsedSec = (now - statsCounterRef.current.lastCheckTime) / 1000;
      if (elapsedSec > 0) {
        setFps(Math.round(statsCounterRef.current.frames / elapsedSec));
        setBandwidthKbps(statsCounterRef.current.bytes / 1024 / elapsedSec);
        statsCounterRef.current.frames = 0;
        statsCounterRef.current.bytes = 0;
        statsCounterRef.current.lastCheckTime = now;
      }
    }, 1000);

    return () => clearInterval(interval);
  }, [isConnected]);

  // Cleanup khi unmount
  useEffect(() => {
    return () => {
      isManualDisconnectRef.current = true;
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      disconnect();
    };
  }, [disconnect]);

  return {
    session,
    isConnected,
    isLoading,
    errorMsg,
    isHostOnline,
    reconnecting,
    isLocalActive,
    transportMode,
    webrtcSupported,
    webrtcFallbackReason,
    remoteStream,
    lastFrameBlob,
    resolution,
    setResolution,
    ping,
    fps,
    bandwidthKbps,
    iceConnectionType,
    videoCodec,
    connect,
    disconnect: manualDisconnect,
    switchMode,
    sendControl,
    updateConfig,
    handleFrameRendered,
  };
}

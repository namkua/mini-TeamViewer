import React, { useState } from "react";
import ConnectModal from "./components/ConnectModal";
import ControlHeader from "./components/ControlHeader";
import RemoteViewport from "./components/RemoteViewport";
import NetworkHUD from "./components/NetworkHUD";
import useRemoteTransport from "./hooks/useRemoteTransport";

export default function App() {
  const [showHUD, setShowHUD] = useState(true);

  const {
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
    disconnect,
    switchMode,
    sendControl,
    updateConfig,
    handleFrameRendered,
  } = useRemoteTransport();

  return (
    <div style={{ width: "100vw", height: "100vh", display: "flex", flexDirection: "column", background: "#0f172a" }}>
      {!isConnected ? (
        <ConnectModal
          onConnect={connect}
          isLoading={isLoading}
          errorMsg={errorMsg}
        />
      ) : (
        <>
          <ControlHeader
            deviceId={session?.deviceId}
            isHostOnline={isHostOnline}
            transportMode={transportMode}
            webrtcSupported={webrtcSupported}
            webrtcFallbackReason={webrtcFallbackReason}
            onSwitchMode={switchMode}
            onDisconnect={disconnect}
            onUpdateConfig={updateConfig}
            showHUD={showHUD}
            setShowHUD={setShowHUD}
          />

          {reconnecting && (
            <div style={{
              background: "#dc2626",
              color: "#ffffff",
              padding: "7px 16px",
              fontSize: 12,
              fontWeight: 600,
              textAlign: "center",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              zIndex: 45
            }}>
              <span>Mất kết nối mạng. Đang tự động kết nối lại...</span>
            </div>
          )}

          <RemoteViewport
            transportMode={transportMode}
            remoteStream={remoteStream}
            lastFrameBlob={lastFrameBlob}
            onSendControl={sendControl}
            onFrameRendered={handleFrameRendered}
            onResolutionDetected={setResolution}
            isHostOnline={isHostOnline}
            isLocalActive={isLocalActive}
          />

          <NetworkHUD
            ping={ping}
            fps={fps}
            bandwidthKbps={bandwidthKbps}
            resolution={resolution}
            transportMode={transportMode}
            iceConnectionType={iceConnectionType}
            videoCodec={videoCodec}
            visible={showHUD}
          />
        </>
      )}
    </div>
  );
}

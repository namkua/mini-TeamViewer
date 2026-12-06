/**
 * WebRTC Telemetry Parser
 * Tách riêng logic đọc pc.getStats() thành hàm thuần để dễ bảo trì & kiểm thử
 */

export const INITIAL_WEBRTC_PREV_STATS = {
  bytesReceived: 0,
  framesDecoded: 0,
  timestamp: 0,
};

function classifyIceConnection(localType, remoteType) {
  if (localType === "relay" || remoteType === "relay") {
    return "TURN Relay";
  }
  if (
    localType === "srflx" ||
    localType === "prflx" ||
    remoteType === "srflx" ||
    remoteType === "prflx"
  ) {
    return "NAT STUN P2P";
  }
  if (localType === "host" && remoteType === "host") {
    return "LAN Direct";
  }
  if (localType || remoteType) {
    return "P2P UDP";
  }
  return null;
}

export function parseWebRTCStats(stats, prevStats = INITIAL_WEBRTC_PREV_STATS) {
  let inboundVideo = null;
  let fallbackSucceededPair = null;
  let transportSelectedPairId = null;

  stats.forEach((report) => {
    if (report.type === "transport" && report.selectedCandidatePairId) {
      transportSelectedPairId = report.selectedCandidatePairId;
    } else if (report.type === "inbound-rtp" && report.kind === "video") {
      inboundVideo = report;
    } else if (
      report.type === "candidate-pair" &&
      report.state === "succeeded" &&
      report.nominated
    ) {
      fallbackSucceededPair = report;
    }
  });

  const selectedPair = transportSelectedPairId
    ? stats.get(transportSelectedPairId) || fallbackSucceededPair
    : fallbackSucceededPair;

  let fps = null;
  let bandwidthKbps = null;
  let resolution = null;
  let videoCodec = null;
  let nextPrevStats = prevStats;

  if (inboundVideo) {
    const nowTs = inboundVideo.timestamp || Date.now();
    const dtSec = prevStats.timestamp > 0 ? (nowTs - prevStats.timestamp) / 1000 : 1;

    if (dtSec > 0 && prevStats.timestamp > 0) {
      const deltaBytes = Math.max(0, (inboundVideo.bytesReceived || 0) - prevStats.bytesReceived);
      bandwidthKbps = deltaBytes / 1024 / dtSec;

      if (typeof inboundVideo.framesPerSecond === "number") {
        fps = Math.round(inboundVideo.framesPerSecond);
      } else {
        const deltaFrames = Math.max(0, (inboundVideo.framesDecoded || 0) - prevStats.framesDecoded);
        fps = Math.round(deltaFrames / dtSec);
      }
    } else if (typeof inboundVideo.framesPerSecond === "number") {
      fps = Math.round(inboundVideo.framesPerSecond);
    }

    nextPrevStats = {
      bytesReceived: inboundVideo.bytesReceived || 0,
      framesDecoded: inboundVideo.framesDecoded || 0,
      timestamp: nowTs,
    };

    if (inboundVideo.frameWidth && inboundVideo.frameHeight) {
      resolution = `${inboundVideo.frameWidth}x${inboundVideo.frameHeight}`;
    }

    if (inboundVideo.codecId) {
      const codecReport = stats.get(inboundVideo.codecId);
      if (codecReport && codecReport.mimeType) {
        const parts = codecReport.mimeType.split("/");
        videoCodec = (parts[1] || codecReport.mimeType).toUpperCase();
      }
    }
  }

  let rttMs = null;
  let iceConnectionType = null;
  if (selectedPair) {
    if (typeof selectedPair.currentRoundTripTime === "number") {
      rttMs = Math.round(selectedPair.currentRoundTripTime * 1000);
    }
    const localCand = selectedPair.localCandidateId
      ? stats.get(selectedPair.localCandidateId)
      : null;
    const remoteCand = selectedPair.remoteCandidateId
      ? stats.get(selectedPair.remoteCandidateId)
      : null;
    iceConnectionType = classifyIceConnection(
      localCand?.candidateType,
      remoteCand?.candidateType
    );
  }

  return {
    fps,
    bandwidthKbps,
    rttMs,
    iceConnectionType,
    videoCodec,
    resolution,
    nextPrevStats,
  };
}

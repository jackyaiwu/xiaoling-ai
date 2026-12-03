// ESP32 全链路协议客户端 (OTA 探测 + 6位验证码激活轮询 + /dev/ws 全双工语音与 MCP 信令)
import {
  ENABLE_ENV_SWITCHER,
  getActiveApiBaseUrl,
  getCurrentEnvProfile,
} from "../../../../config/envConfig";

export interface Esp32DeviceConfig {
  otaUrl: string;
  deviceMac: string;
  clientId: string;
  deviceName: string;
}

export function resolveDefaultOtaUrl(): string {
  const saved = localStorage.getItem("voiceai_admin_esp32_ota_url");
  if (saved && saved.trim()) {
    return normalizeOtaUrl(saved.trim());
  }
  if (ENABLE_ENV_SWITCHER) {
    const envProfile = getCurrentEnvProfile();
    if (envProfile?.otaBaseUrl) {
      return envProfile.otaBaseUrl;
    }
  }
  const activeApiBaseUrl = getActiveApiBaseUrl();
  if (activeApiBaseUrl && activeApiBaseUrl.startsWith("http")) {
    return `${activeApiBaseUrl.replace(/\/$/, "")}/dev/ota`;
  }
  const host = window.location.hostname || "127.0.0.1";
  const protocol = window.location.protocol === "https:" ? "https:" : "http:";
  if (host === "localhost" || host === "127.0.0.1") {
    return "http://127.0.0.1:8010/dev/ota";
  }
  return `${protocol}//${host}:8010/dev/ota`;
}

export function normalizeOtaUrl(url: string): string {
  if (!url || !url.trim()) return "http://127.0.0.1:8010/dev/ota";
  const clean = url.trim().replace("/dvc/ota", "/dev/ota").replace(/\/+$/, "");
  if (clean.endsWith("/ota")) {
    const base = clean.slice(0, -4);
    return base.endsWith("/dev") ? `${base}/ota` : `${base}/dev/ota`;
  }
  return clean;
}

export function getActivateUrl(otaUrl: string): string {
  return `${otaUrl.replace(/\/+$/, "")}/activate`;
}

export function generateRandomMac(): string {
  const hex = "0123456789ABCDEF";
  const parts: string[] = [];
  for (let i = 0; i < 6; i++) {
    const b1 = hex.charAt(Math.floor(Math.random() * 16));
    const b2 = hex.charAt(Math.floor(Math.random() * 16));
    parts.push(`${b1}${b2}`);
  }
  return parts.join(":");
}

export async function checkActivationStatus(
  activateUrl: string,
  config: Esp32DeviceConfig
): Promise<number> {
  const res = await fetch(activateUrl, {
    method: "POST",
    headers: {
      "Device-Id": config.deviceMac,
      "Client-Id": config.clientId,
    },
  });
  return res.status;
}

export async function sendOtaDiscovery(
  otaUrl: string,
  config: Esp32DeviceConfig
): Promise<any> {
  const res = await fetch(otaUrl, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Device-Id": config.deviceMac,
      "Client-Id": config.clientId,
    },
    body: JSON.stringify({
      application: {
        version: "1.0.0",
      },
      board: {
        type: config.deviceName || "ESP32-S3-BOX-3",
      },
    }),
  });

  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    if (res.status === 404) {
      detail += ` (路径未找到，请确认是否为 /dev/ota)`;
    }
    throw new Error(`OTA 探测响应异常: ${detail}`);
  }

  return await res.json();
}

export function resolveWsUrlFromOta(
  targetOtaUrl: string,
  otaResult: any,
  config: Esp32DeviceConfig
): string {
  const { websocket } = otaResult || {};
  if (!websocket || !websocket.url) {
    throw new Error("OTA 响应中缺少有效的 websocket.url 地址");
  }

  const connUrl = new URL(websocket.url);

  try {
    const otaParsed = new URL(targetOtaUrl);
    const isOtaRemote =
      otaParsed.hostname !== "localhost" && otaParsed.hostname !== "127.0.0.1";
    const isWsLocal =
      connUrl.hostname === "localhost" || connUrl.hostname === "127.0.0.1";
    if (isOtaRemote && isWsLocal) {
      connUrl.hostname = otaParsed.hostname;
    }
    if (otaParsed.protocol === "https:" && connUrl.protocol === "ws:") {
      connUrl.protocol = "wss:";
      if (connUrl.port === "8000" || connUrl.port === "8088" || connUrl.port === "8010" || connUrl.port === "8098") {
        connUrl.port = otaParsed.port || "";
      }
    }
  } catch {
    // Ignore URL adaptation errors
  }

  if (websocket.token) {
    const authVal = websocket.token.startsWith("Bearer ")
      ? websocket.token
      : `Bearer ${websocket.token}`;
    connUrl.searchParams.append("authorization", authVal);
  }

  connUrl.searchParams.append("device-id", config.deviceMac);
  connUrl.searchParams.append("client-id", config.clientId);

  return connUrl.toString();
}

export const EMOTION_EMOJI_MAP: Record<string, string> = {
  neutral: "😐",
  happy: "😊",
  sad: "😔",
  angry: "😠",
  fearful: "😨",
  disgusted: "🤢",
  surprised: "😲",
  cry: "😭",
};

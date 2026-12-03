// XiaoLing 小灵硬件与仿真管理台运行环境配置中心 (dev / prd / local 动态切换)
// 关闭手动切换时，统一使用配置中的 VITE_API_BASE_URL（为空时走当前同源 / Vite 本地代理）
export const ENABLE_ENV_SWITCHER = false;

export type VoiceAiEnv = "dev" | "prd" | "local";

export interface EnvProfile {
  id: VoiceAiEnv;
  name: string;
  badge: string;
  colorName: "amber" | "emerald" | "sky";
  apiBaseUrl: string;
  otaBaseUrl: string;
}

export const ENV_PROFILES: Record<VoiceAiEnv, EnvProfile> = {
  dev: {
    id: "dev",
    name: "开发环境",
    badge: "DEV",
    colorName: "amber",
    apiBaseUrl: "https://dev.example.com",
    otaBaseUrl: "https://dev.example.com/dev/ota",
  },
  prd: {
    id: "prd",
    name: "生产环境",
    badge: "PRD",
    colorName: "emerald",
    apiBaseUrl: "https://api.example.com",
    otaBaseUrl: "https://api.example.com/dev/ota",
  },
  local: {
    id: "local",
    name: "本地开发",
    badge: "LOCAL",
    colorName: "sky",
    apiBaseUrl: "http://localhost:8010",
    otaBaseUrl: "http://localhost:8010/dev/ota",
  },
};

const STORAGE_KEY_ENV = "xiaoling_admin_env";

export function getCurrentEnv(): VoiceAiEnv {
  try {
    const urlParams = new URLSearchParams(window.location.search);
    const queryEnv = urlParams.get("env") as VoiceAiEnv | null;
    if (queryEnv && (queryEnv === "dev" || queryEnv === "prd" || queryEnv === "local")) {
      localStorage.setItem(STORAGE_KEY_ENV, queryEnv);
      return queryEnv;
    }
    const saved = localStorage.getItem(STORAGE_KEY_ENV) as VoiceAiEnv | null;
    if (saved && (saved === "dev" || saved === "prd" || saved === "local")) {
      return saved;
    }
  } catch {
    // ignore storage access error
  }
  return "dev";
}

export function getCurrentEnvProfile(): EnvProfile {
  return ENV_PROFILES[getCurrentEnv()];
}

export function getConfiguredApiBaseUrl(): string {
  const raw = import.meta.env.VITE_API_BASE_URL;
  return typeof raw === "string" ? raw.trim().replace(/\/+$/, "") : "";
}

export function getActiveApiBaseUrl(): string {
  if (!ENABLE_ENV_SWITCHER) {
    return getConfiguredApiBaseUrl();
  }
  return getCurrentEnvProfile().apiBaseUrl;
}

export function setCurrentEnv(targetEnv: VoiceAiEnv): void {
  const PRESERVED_KEYS = [STORAGE_KEY_ENV, "theme", "sidebar-expanded"];

  try {
    localStorage.setItem(STORAGE_KEY_ENV, targetEnv);

    const keysToRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && !PRESERVED_KEYS.includes(key)) {
        keysToRemove.push(key);
      }
    }
    keysToRemove.forEach((k) => localStorage.removeItem(k));
    sessionStorage.clear();
  } catch (err) {
    console.error("Failed to clean storage during environment switch:", err);
  }
}

export function switchEnvironment(targetEnv: VoiceAiEnv): void {
  setCurrentEnv(targetEnv);
  window.location.replace("/signin");
}

import { getActiveApiBaseUrl } from "../config/envConfig";

const ACCESS_TOKEN_KEY = "voiceai_access_token";
const REFRESH_TOKEN_KEY = "voiceai_refresh_token";

export const API_BASE_URL = getActiveApiBaseUrl();

type ApiFetchOptions = RequestInit & {
  auth?: boolean;
};

const APP_VERSION_HEADER =
  import.meta.env.VITE_APP_VERSION?.trim() || "1.5.8";
const CLIENT_ENV_HEADER = import.meta.env.DEV ? "develop" : "release";
const CLIENT_TIMEZONE_HEADER = (() => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai";
  } catch {
    return "Asia/Shanghai";
  }
})();
const ACCEPT_LANGUAGE_HEADER = (() => {
  try {
    return (
      (typeof navigator !== "undefined" && navigator.language) ||
      "zh-CN"
    ).replace(/_/g, "-");
  } catch {
    return "zh-CN";
  }
})();

function generateRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `req_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;
  }
  return `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function buildHeaders(
  headers: HeadersInit | undefined,
  token: string | null,
  authEnabled: boolean,
): Headers {
  const mergedHeaders = new Headers(headers);

  if (!mergedHeaders.has("X-Client-Platform")) {
    mergedHeaders.set("X-Client-Platform", "web");
  }
  if (!mergedHeaders.has("X-App-Version")) {
    mergedHeaders.set("X-App-Version", APP_VERSION_HEADER);
  }
  if (!mergedHeaders.has("X-Client-Env")) {
    mergedHeaders.set("X-Client-Env", CLIENT_ENV_HEADER);
  }
  if (!mergedHeaders.has("X-Request-Id")) {
    mergedHeaders.set("X-Request-Id", generateRequestId());
  }
  if (!mergedHeaders.has("X-Timezone")) {
    mergedHeaders.set("X-Timezone", CLIENT_TIMEZONE_HEADER);
  }
  if (!mergedHeaders.has("Accept-Language")) {
    mergedHeaders.set("Accept-Language", ACCEPT_LANGUAGE_HEADER);
  }

  if (authEnabled && token) {
    mergedHeaders.set("Authorization", `Bearer ${token}`);
  }

  if (!mergedHeaders.has("Content-Type") && !(headers instanceof FormData)) {
    mergedHeaders.set("Content-Type", "application/json");
  }

  return mergedHeaders;
}

export interface ApiResponse<T = any> {
  success: boolean;
  code: string;
  message: string;
  data: T;
}

export interface PageData<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
}

export class ApiError extends Error {
  code: number;
  errorCode: string;
  constructor(message: string, code: number, errorCode = "HTTP_ERROR") {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.errorCode = errorCode;
  }
}

export function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  if (
    err &&
    typeof err === "object" &&
    "message" in err &&
    typeof (err as { message?: unknown }).message === "string" &&
    (err as { message: string }).message
  ) {
    return (err as { message: string }).message;
  }
  return fallback;
}

async function parseErrorPayload(
  response: Response,
): Promise<{ message: string; errorCode: string }> {
  try {
    const data = await response.json();
    const errorCode =
      typeof data?.code === "string" ? data.code : `HTTP_${response.status}`;
    if (typeof data?.message === "string" && data.message) {
      return { message: data.message, errorCode };
    }
  } catch {
    // Ignore parse errors; fallback to status text.
  }
  return {
    message: response.statusText || `HTTP ${response.status}`,
    errorCode: `HTTP_${response.status}`,
  };
}

function unwrapApiResponse<T>(raw: any, status: number): T {
  if (
    raw &&
    typeof raw === "object" &&
    typeof raw.success === "boolean" &&
    typeof raw.code === "string" &&
    "data" in raw
  ) {
    if (!raw.success) {
      throw new ApiError(raw.message || "请求处理失败", status, raw.code);
    }
    return raw.data as T;
  }
  return raw as T;
}

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function setAccessToken(token: string): void {
  localStorage.setItem(ACCESS_TOKEN_KEY, token);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function setRefreshToken(token: string): void {
  localStorage.setItem(REFRESH_TOKEN_KEY, token);
}

export function clearTokens(): void {
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
}

export function isAuthenticated(): boolean {
  return Boolean(getAccessToken());
}

export function getEmailFromToken(): string | null {
  const token = getAccessToken();
  if (!token) return null;
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join(""),
    );
    const parsed = JSON.parse(jsonPayload);
    return typeof parsed?.email === "string" && parsed.email ? parsed.email : null;
  } catch {
    return null;
  }
}

function redirectToSignIn(): void {
  if (window.location.pathname !== "/signin") {
    window.location.assign("/signin");
  }
}

interface RefreshTokenPayload {
  access_token: string;
  token_type: string;
  expires_in: number;
}

let refreshPromise: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) {
    return refreshPromise;
  }

  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    clearTokens();
    return null;
  }

  refreshPromise = (async () => {
    try {
      const url = `${getActiveApiBaseUrl()}/pbl/auth/refresh`;
      const res = await fetch(url, {
        method: "POST",
        headers: buildHeaders(undefined, null, false),
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      if (!res.ok) {
        clearTokens();
        return null;
      }

      const raw = await res.json();
      const data = unwrapApiResponse<RefreshTokenPayload>(raw, res.status);
      if (data.access_token) {
        setAccessToken(data.access_token);
        return data.access_token;
      }

      clearTokens();
      return null;
    } catch {
      clearTokens();
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function handleFetchResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const { message, errorCode } = await parseErrorPayload(response);
    throw new ApiError(message, response.status, errorCode);
  }
  if (response.status === 204) {
    return {} as T;
  }
  const raw = await response.json();
  return unwrapApiResponse<T>(raw, response.status);
}

export async function apiFetch<T>(
  endpoint: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const { auth = true, headers, ...restOptions } = options;
  const token = getAccessToken();

  const targetUrl = endpoint.startsWith("http")
    ? endpoint
    : `${getActiveApiBaseUrl()}${endpoint}`;

  const requestHeaders = buildHeaders(headers, token, auth);

  let response: Response;
  try {
    response = await fetch(targetUrl, {
      ...restOptions,
      headers: requestHeaders,
    });
  } catch (err: unknown) {
    throw new Error(
      "无法连接后端服务，请检查后端是否启动及代理配置: " +
        getErrorMessage(err, "网络错误"),
    );
  }

  if (response.status === 401 && auth) {
    const refreshedToken = await refreshAccessToken();
    if (refreshedToken) {
      const retryHeaders = buildHeaders(headers, refreshedToken, true);
      const retryResponse = await fetch(targetUrl, {
        ...restOptions,
        headers: retryHeaders,
      });
      return handleFetchResponse<T>(retryResponse);
    }

    clearTokens();
    redirectToSignIn();
    throw new ApiError("登录状态已过期，请重新登录", 401, "UNAUTHORIZED");
  }

  return handleFetchResponse<T>(response);
}

import { getActiveApiBaseUrl } from "../config/envConfig";
import {
  apiFetch,
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setAccessToken,
  setRefreshToken,
  getEmailFromToken,
} from "./apiClient";

const USER_INFO_KEY = "voiceai_user_info";

export function getStoredUser(): UserProfile | null {
  try {
    const raw = localStorage.getItem(USER_INFO_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setStoredUser(user: UserProfile): void {
  localStorage.setItem(USER_INFO_KEY, JSON.stringify(user));
}

export function clearStoredUser(): void {
  localStorage.removeItem(USER_INFO_KEY);
}

export interface AuthConfig {
  password_enabled: boolean;
  microsoft_enabled: boolean;
  azure_tenant_id: string;
  azure_client_id: string;
}

export interface UserProfile {
  id: string;
  email: string;
  status: string;
  created_at: string;
  last_login_at?: string | null;
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfile;
}

function persistLoginSession(data: LoginResponse): void {
  if (data.access_token) {
    setAccessToken(data.access_token);
  }
  if (data.refresh_token) {
    setRefreshToken(data.refresh_token);
  }
  if (data.user) {
    setStoredUser(data.user);
  }
}

export const authService = {
  async getAuthConfig(): Promise<AuthConfig> {
    return apiFetch<AuthConfig>("/pbl/auth/config", {
      method: "GET",
      auth: false,
    });
  },

  async loginWithPassword(
    email: string,
    password: string,
  ): Promise<LoginResponse> {
    const data = await apiFetch<LoginResponse>("/pbl/auth/login", {
      method: "POST",
      auth: false,
      body: JSON.stringify({
        provider: "password",
        email: email.trim(),
        password,
      }),
    });

    persistLoginSession(data);
    return data;
  },

  async loginWithMicrosoft(
    code: string,
    redirectUri: string,
    codeVerifier?: string | null,
  ): Promise<LoginResponse> {
    const payload: Record<string, string> = {
      provider: "microsoft",
      credential: code,
      redirect_uri: redirectUri,
    };
    if (codeVerifier && codeVerifier.trim()) {
      payload.code_verifier = codeVerifier.trim();
    }
    const data = await apiFetch<LoginResponse>("/pbl/auth/login", {
      method: "POST",
      auth: false,
      body: JSON.stringify(payload),
    });

    persistLoginSession(data);
    return data;
  },

  async getProfile(): Promise<UserProfile> {
    const profile = await apiFetch<UserProfile>("/usr/me", {
      method: "GET",
      auth: true,
    });
    if (profile.email) {
      setStoredUser(profile);
    }
    return profile;
  },

  getCurrentUserEmail(): string {
    const stored = getStoredUser();
    if (stored?.email) return stored.email;
    const tokenEmail = getEmailFromToken();
    if (tokenEmail) return tokenEmail;
    return "";
  },

  logout(): void {
    const accessToken = getAccessToken();
    const refreshToken = getRefreshToken();
    clearTokens();
    clearStoredUser();

    // 同步向后端发起异步凭据注销，吊销服务端 usr_tokens 中的持久化 Refresh Token (NEW-14)
    if (accessToken || refreshToken) {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        "X-Client-Platform": "web",
      };
      if (accessToken) {
        headers["Authorization"] = `Bearer ${accessToken}`;
      }
      void fetch(`${getActiveApiBaseUrl()}/usr/logout`, {
        method: "POST",
        headers,
        body: JSON.stringify(
          refreshToken ? { refresh_token: refreshToken } : {},
        ),
        keepalive: true,
      }).catch(() => {
        // 本地状态已清理，网络抖动静默忽略
      });
    }
  },
};

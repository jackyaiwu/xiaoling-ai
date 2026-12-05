import { FormEvent, useCallback, useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import PageMeta from "../../../components/common/PageMeta";
import Alert from "../../../components/ui/alert/Alert";
import {
  ENABLE_ENV_SWITCHER,
  ENV_PROFILES,
  VoiceAiEnv,
  getCurrentEnv,
  setCurrentEnv,
} from "../../../config/envConfig";
import { AuthConfig, authService } from "../../../services/authService";

function toBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function generateSecureRandomToken(byteLength: number): string {
  const buf = new Uint8Array(byteLength);
  window.crypto.getRandomValues(buf);
  return toBase64Url(buf);
}

async function computePkceChallengeS256(verifier: string): Promise<string | null> {
  if (!window.crypto?.subtle) {
    return null;
  }
  const encoded = new TextEncoder().encode(verifier);
  const digest = await window.crypto.subtle.digest("SHA-256", encoded);
  return toBase64Url(new Uint8Array(digest));
}

export default function SignInPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [currentEnv, setEnvState] = useState<VoiceAiEnv>(() => getCurrentEnv());
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isRedirecting, setIsRedirecting] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null);
  const [isLoadingConfig, setIsLoadingConfig] = useState(true);
  const [configError, setConfigError] = useState("");
  const currentProfile = ENV_PROFILES[currentEnv];
  const isBusy = isSubmitting || isRedirecting;

  const loadAuthConfig = useCallback(async () => {
    setIsLoadingConfig(true);
    setConfigError("");
    try {
      const cfg = await authService.getAuthConfig();
      setAuthConfig(cfg);
    } catch (err: any) {
      setAuthConfig(null);
      setConfigError(err?.message || "无法获取服务端认证配置，请确认后端服务已启动");
    } finally {
      setIsLoadingConfig(false);
    }
  }, []);

  useEffect(() => {
    void loadAuthConfig();
  }, [currentEnv, loadAuthConfig]);

  const redirectTarget =
    (location.state as { from?: { pathname?: string; search?: string } } | null)
      ?.from?.pathname
      ? `${(location.state as { from: { pathname: string; search?: string } }).from.pathname}${(location.state as { from: { pathname: string; search?: string } }).from.search || ""}`
      : "/";

  const handleSelectEnv = (targetEnv: VoiceAiEnv) => {
    if (isBusy || targetEnv === currentEnv) return;
    setCurrentEnv(targetEnv);
    setEnvState(targetEnv);
    setErrorMessage("");
  };

  const handlePasswordLogin = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (isBusy) return;

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setErrorMessage("请输入管理员邮箱和密码");
      return;
    }

    setIsSubmitting(true);
    setErrorMessage("");

    try {
      await authService.loginWithPassword(trimmedEmail, password);
      navigate(redirectTarget, { replace: true });
    } catch (err: any) {
      setErrorMessage(err?.message || "账号或密码错误，请重试");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleMicrosoftLogin = async () => {
    if (isBusy) return;
    setIsRedirecting(true);
    setErrorMessage("");

    try {
      const tenantId = (authConfig?.azure_tenant_id || "").trim();
      const clientId = (authConfig?.azure_client_id || "").trim();
      if (!tenantId || !clientId) {
        throw new Error(
          "尚未配置 Microsoft Entra ID（请在服务端 config.yaml 的 azure_auth 中配置 tenant_id 与 client_id）"
        );
      }
      const redirectUri = `${window.location.origin}/auth/callback`;
      const state = generateSecureRandomToken(24);
      sessionStorage.setItem("ms_auth_state", state);

      const codeVerifier = generateSecureRandomToken(48);
      const codeChallenge = await computePkceChallengeS256(codeVerifier);
      if (codeChallenge) {
        sessionStorage.setItem("ms_pkce_verifier", codeVerifier);
      } else {
        sessionStorage.removeItem("ms_pkce_verifier");
      }

      let authUrl =
        `https://login.microsoftonline.com/${tenantId}/oauth2/v2.0/authorize` +
        `?client_id=${encodeURIComponent(clientId)}` +
        `&response_type=code` +
        `&redirect_uri=${encodeURIComponent(redirectUri)}` +
        `&response_mode=query` +
        `&scope=${encodeURIComponent("openid profile email User.Read")}` +
        `&state=${encodeURIComponent(state)}`;

      if (codeChallenge) {
        authUrl +=
          `&code_challenge=${encodeURIComponent(codeChallenge)}` +
          `&code_challenge_method=S256`;
      }

      window.location.href = authUrl;
    } catch (err: any) {
      setIsRedirecting(false);
      setErrorMessage(err.message || "初始化 Microsoft SSO 跳转失败");
    }
  };

  return (
    <>
      <PageMeta
        title="管理员登录 | 小灵"
        description="小灵管理控制台统一身份认证"
      />
      <div className="min-h-screen flex items-center justify-center p-4 bg-gray-50 dark:bg-gray-900 transition-colors">
        <div className="w-full max-w-md bg-white dark:bg-gray-800 rounded-2xl border border-gray-200 dark:border-gray-700 shadow-xl p-6 sm:p-10 text-center">
          {/* Brand Logo */}
          <div className="inline-flex w-16 h-16 rounded-2xl items-center justify-center mb-4">
            <img
              src="/logo.png"
              alt="小灵 Logo"
              className="w-16 h-16 object-contain drop-shadow-md"
            />
          </div>

          <h1 className="text-2xl font-bold text-gray-800 dark:text-white">
            小灵控制台
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-1 mb-6">
            企业级统一语音大模型管理与硬件调度中心
          </p>

          {/* 运行环境选择器（通过 ENABLE_ENV_SWITCHER 控制显隐） */}
          {ENABLE_ENV_SWITCHER && (
            <div className="mb-6 text-left">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium text-gray-500 dark:text-gray-400">
                  运行环境
                </span>
                <span
                  className="text-[11px] font-mono text-gray-400 dark:text-gray-500 truncate max-w-[230px]"
                  title={currentProfile.apiBaseUrl}
                >
                  {currentProfile.apiBaseUrl}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2 p-1 rounded-xl bg-gray-100 dark:bg-gray-900/70 border border-gray-200/80 dark:border-gray-700/80">
                {(["dev", "prd", "local"] as VoiceAiEnv[]).map((envKey) => {
                  const profile = ENV_PROFILES[envKey];
                  const isSelected = currentEnv === envKey;
                  const dotColor =
                    envKey === "prd"
                      ? "bg-emerald-500"
                      : envKey === "local"
                        ? "bg-sky-500"
                        : "bg-amber-500";
                  const activeClass =
                    envKey === "prd"
                      ? "bg-white dark:bg-gray-800 text-emerald-700 dark:text-emerald-300 shadow-xs ring-1 ring-emerald-200 dark:ring-emerald-800/70"
                      : envKey === "local"
                        ? "bg-white dark:bg-gray-800 text-sky-700 dark:text-sky-300 shadow-xs ring-1 ring-sky-200 dark:ring-sky-800/70"
                        : "bg-white dark:bg-gray-800 text-amber-700 dark:text-amber-300 shadow-xs ring-1 ring-amber-200 dark:ring-amber-800/70";
                  return (
                    <button
                      key={envKey}
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleSelectEnv(envKey)}
                      className={`flex items-center justify-center gap-1.5 py-2 px-2 rounded-lg text-xs font-medium transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${
                        isSelected
                          ? activeClass
                          : "text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200"
                      }`}
                    >
                      <span className={`w-2 h-2 rounded-full shrink-0 ${dotColor}`} />
                      <span>{profile.name}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {errorMessage && (
            <div className="mb-6 text-left">
              <Alert variant="error" title="认证异常" message={errorMessage} />
            </div>
          )}

          {isLoadingConfig ? (
            <div className="py-8 space-y-3 animate-pulse">
              <div className="h-10 rounded-xl bg-gray-100 dark:bg-gray-700/60" />
              <div className="h-10 rounded-xl bg-gray-100 dark:bg-gray-700/60" />
              <div className="h-11 rounded-xl bg-gray-200 dark:bg-gray-700" />
            </div>
          ) : configError || !authConfig ? (
            <div className="space-y-4 text-left">
              <Alert
                variant="error"
                title="认证配置加载失败"
                message={configError || "未获取到有效的认证配置"}
              />
              <button
                type="button"
                onClick={() => void loadAuthConfig()}
                className="w-full py-2.5 px-4 rounded-xl border border-gray-300 dark:border-gray-600 text-sm font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:hover:bg-gray-700 transition cursor-pointer"
              >
                重新加载
              </button>
            </div>
          ) : (
            <>
              {/* Email + Password Login Form */}
              {authConfig.password_enabled && (
                <form onSubmit={handlePasswordLogin} className="space-y-4 text-left">
                  <div>
                    <label
                      htmlFor="signin-email"
                      className="block text-xs font-medium text-gray-600 dark:text-gray-300 mb-1.5"
                    >
                      管理员邮箱
                    </label>
                    <input
                      id="signin-email"
                      type="email"
                      autoComplete="username"
                      required
                      disabled={isBusy}
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="admin@example.com"
                      className="w-full px-3.5 py-2.5 rounded-xl border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900/70 text-sm text-gray-800 dark:text-gray-100 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-500/30 focus:border-brand-500 transition disabled:opacity-50"
                    />
                  </div>

                  <div>
                    <label
                      htmlFor="signin-password"
                      className="block text-xs font-medium text-gray-600 dark:text-gray-300 mb-1.5"
                    >
                      密码
                    </label>
                    <div className="relative">
                      <input
                        id="signin-password"
                        type={showPassword ? "text" : "password"}
                        autoComplete="current-password"
                        required
                        disabled={isBusy}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="请输入密码"
                        className="w-full px-3.5 py-2.5 pr-11 rounded-xl border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900/70 text-sm text-gray-800 dark:text-gray-100 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-500/30 focus:border-brand-500 transition disabled:opacity-50"
                      />
                      <button
                        type="button"
                        tabIndex={-1}
                        disabled={isBusy}
                        onClick={() => setShowPassword((prev) => !prev)}
                        aria-label={showPassword ? "隐藏密码" : "显示密码"}
                        className="absolute inset-y-0 right-0 px-3 flex items-center text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 transition cursor-pointer disabled:opacity-50"
                      >
                        {showPassword ? (
                          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              strokeWidth={2}
                              d="M13.875 18.825A10.05 10.05 0 0112 19c-4.478 0-8.268-2.943-9.543-7a9.97 9.97 0 011.563-3.029m5.858.908a3 3 0 114.243 4.243M9.878 9.878l4.242 4.242M9.88 9.88l-3.29-3.29m7.532 7.532l3.29 3.29M3 3l3.59 3.59m0 0A9.953 9.953 0 0112 5c4.478 0 8.268 2.943 9.543 7a10.025 10.025 0 01-4.132 5.411m0 0L21 21"
                            />
                          </svg>
                        ) : (
                          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                            <path
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              strokeWidth={2}
                              d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"
                            />
                            <path
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              strokeWidth={2}
                              d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z"
                            />
                          </svg>
                        )}
                      </button>
                    </div>
                  </div>

                  <button
                    type="submit"
                    disabled={isBusy}
                    className="w-full py-3 px-5 rounded-xl bg-brand-500 hover:bg-brand-600 text-white font-semibold text-sm transition shadow-sm hover:shadow cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {isSubmitting ? "正在登录..." : "账号密码登录"}
                  </button>
                </form>
              )}

              {/* Divider */}
              {authConfig.password_enabled && authConfig.microsoft_enabled && (
                <div className="relative my-5">
                  <div className="absolute inset-0 flex items-center">
                    <div className="w-full border-t border-gray-200 dark:border-gray-700" />
                  </div>
                  <div className="relative flex justify-center text-xs">
                    <span className="px-3 bg-white dark:bg-gray-800 text-gray-400 dark:text-gray-500">
                      或使用企业单点登录
                    </span>
                  </div>
                </div>
              )}

              {/* Microsoft Entra ID SSO Login Button */}
              {authConfig.microsoft_enabled && (
                <div className="space-y-4">
                  <button
                    type="button"
                    onClick={handleMicrosoftLogin}
                    disabled={isBusy}
                    className={
                      authConfig.password_enabled
                        ? "w-full flex items-center justify-center gap-3.5 py-3 px-5 rounded-xl border border-gray-300 dark:border-gray-600 bg-white hover:bg-gray-50 dark:bg-gray-750 dark:hover:bg-gray-700 text-gray-800 dark:text-gray-100 font-semibold text-sm transition shadow-sm hover:shadow hover:border-gray-400 dark:hover:border-gray-500 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                        : "w-full flex items-center justify-center gap-3.5 py-3.5 px-5 rounded-xl bg-brand-500 hover:bg-brand-600 text-white font-semibold text-sm transition shadow-sm hover:shadow cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                    }
                  >
                    {/* Microsoft 4-Color Squares */}
                    <svg className="w-5 h-5 shrink-0" viewBox="0 0 23 23">
                      <rect x="1" y="1" width="10" height="10" fill="#f25022" />
                      <rect x="12" y="1" width="10" height="10" fill="#7fba00" />
                      <rect x="1" y="12" width="10" height="10" fill="#00a4ef" />
                      <rect x="12" y="12" width="10" height="10" fill="#ffb900" />
                    </svg>
                    <span>
                      {isRedirecting
                        ? "正在跳转 Microsoft 身份验证..."
                        : "使用 Microsoft 账号登录 (Entra ID)"}
                    </span>
                  </button>
                </div>
              )}

              <div className="mt-8 pt-5 border-t border-gray-100 dark:border-gray-700/60 text-xs text-gray-400">
                {authConfig.password_enabled && authConfig.microsoft_enabled
                  ? "支持管理员邮箱密码登录与 Microsoft Entra ID 企业单点登录"
                  : authConfig.microsoft_enabled
                    ? "请使用企业 Microsoft Entra ID 账号单点登录"
                    : "请使用管理员邮箱密码登录"}
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}

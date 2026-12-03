import { useEffect, useRef, useState } from "react";
import { useSearchParams, useNavigate } from "react-router";
import { authService } from "../../../services/authService";
import PageMeta from "../../../components/common/PageMeta";
import Alert from "../../../components/ui/alert/Alert";
import SpinnerTwo from "../../../components/ui/spinner/SpinnerTwo";

export default function MicrosoftCallbackPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const hasHandledRef = useRef(false);

  useEffect(() => {
    if (hasHandledRef.current) return;
    hasHandledRef.current = true;

    const code = searchParams.get("code");
    const state = searchParams.get("state");
    const error = searchParams.get("error");
    const errorDescription = searchParams.get("error_description");

    if (error) {
      sessionStorage.removeItem("ms_auth_state");
      sessionStorage.removeItem("ms_pkce_verifier");
      setErrorMessage(
        errorDescription || `Microsoft 授权拒绝: ${error}`,
      );
      return;
    }

    const expectedState = sessionStorage.getItem("ms_auth_state");
    const pkceVerifier = sessionStorage.getItem("ms_pkce_verifier");
    sessionStorage.removeItem("ms_auth_state");
    sessionStorage.removeItem("ms_pkce_verifier");
    if (!expectedState || !state || state !== expectedState) {
      setErrorMessage("OAuth 状态参数 (state) 校验失败或已过期，请返回重新发起登录。");
      return;
    }

    if (!code) {
      setErrorMessage("回调中未包含有效的授权码 (code)，请重新登录。");
      return;
    }

    const redirectUri = `${window.location.origin}/auth/callback`;

    authService
      .loginWithMicrosoft(code, redirectUri, pkceVerifier)
      .then(() => {
        navigate("/", { replace: true });
      })
      .catch((err: any) => {
        setErrorMessage(
          err.message || "未能通过 Microsoft Entra ID 完成认证，请重试。",
        );
      });
  }, [searchParams, navigate]);

  return (
    <>
      <PageMeta
        title="Microsoft 认证中 | 小灵"
        description="正在通过 Microsoft Entra ID 单点登录验证"
      />
      <div className="min-h-screen flex items-center justify-center p-4 bg-gray-50 dark:bg-gray-900 transition-colors">
        <div className="w-full max-w-md bg-white dark:bg-gray-800 rounded-2xl border border-gray-200 dark:border-gray-700 shadow-xl p-8 text-center space-y-6">
          <div className="inline-flex w-12 h-12 rounded-2xl bg-gray-100 dark:bg-gray-700 items-center justify-center shadow-sm">
            {/* Microsoft 4-Color Logo */}
            <svg className="w-6 h-6" viewBox="0 0 23 23">
              <rect x="1" y="1" width="10" height="10" fill="#f25022" />
              <rect x="12" y="1" width="10" height="10" fill="#7fba00" />
              <rect x="1" y="12" width="10" height="10" fill="#00a4ef" />
              <rect x="12" y="12" width="10" height="10" fill="#ffb900" />
            </svg>
          </div>

          {errorMessage ? (
            <div className="space-y-4">
              <Alert variant="error" title="认证失败" message={errorMessage} />
              <button
                onClick={() => navigate("/signin", { replace: true })}
                className="w-full py-2.5 px-4 bg-brand-500 hover:bg-brand-600 text-white font-medium rounded-xl text-sm transition"
              >
                返回登录页
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              <h2 className="text-xl font-bold text-gray-800 dark:text-white">
                正在通过 Microsoft 验证身份
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                正在向 Microsoft Entra ID 企业身份目录校验授权凭证并交换会话令牌，请稍候...
              </p>
              <div className="flex justify-center pt-2">
                <SpinnerTwo />
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  );
}

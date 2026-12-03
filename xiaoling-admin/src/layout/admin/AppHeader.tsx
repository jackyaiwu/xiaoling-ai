import { useState, useRef, useEffect } from "react";
import { useNavigate } from "react-router";
import { useSidebar } from "../../context/SidebarContext";
import { authService } from "../../services/authService";
import {
  ENABLE_ENV_SWITCHER,
  getCurrentEnv,
  getCurrentEnvProfile,
} from "../../config/envConfig";

const AppHeader: React.FC = () => {
  const { isMobileOpen, toggleSidebar, toggleMobileSidebar } = useSidebar();
  const navigate = useNavigate();
  const [userDropdownOpen, setUserDropdownOpen] = useState(false);

  // 优先从已持久化的信息或 JWT Token 中直接解析真实邮箱，首屏 0 延迟秒出
  const initialEmail = authService.getCurrentUserEmail();
  const [userEmail, setUserEmail] = useState<string>(initialEmail);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // 异步向后端确认最新档案并同步
    authService
      .getProfile()
      .then((profile) => {
        if (profile?.email) {
          setUserEmail(profile.email);
        }
      })
      .catch(() => {
        // 保持本地 Token 解析出的真实邮箱
      });
  }, []);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        dropdownRef.current &&
        !dropdownRef.current.contains(event.target as Node)
      ) {
        setUserDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, []);

  const handleToggle = () => {
    if (window.innerWidth >= 1024) {
      toggleSidebar();
    } else {
      toggleMobileSidebar();
    }
  };

  const handleLogout = () => {
    authService.logout();
    navigate("/signin");
  };

  const currentEnv = getCurrentEnv();
  const currentProfile = getCurrentEnvProfile();
  const envBadgeCls =
    currentEnv === "prd"
      ? "bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
      : currentEnv === "local"
        ? "bg-sky-50 text-sky-700 border-sky-300 dark:bg-sky-950/40 dark:text-sky-300 dark:border-sky-800"
        : "bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800";
  const envDotCls =
    currentEnv === "prd"
      ? "bg-emerald-500"
      : currentEnv === "local"
        ? "bg-sky-500"
        : "bg-amber-500";

  // 提取头像文字：优先取邮箱首字母
  const avatarText = userEmail
    ? userEmail.split("@")[0].slice(0, 2).toUpperCase()
    : "AD";

  return (
    <header className="sticky top-0 flex w-full bg-white border-b border-gray-200 z-30">
      <div className="flex items-center justify-between grow px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <button
            className="flex items-center justify-center w-10 h-10 text-gray-500 rounded-lg hover:bg-gray-100 transition cursor-pointer"
            onClick={handleToggle}
            aria-label="切换侧边栏"
          >
            <svg
              className="w-5 h-5"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
              xmlns="http://www.w3.org/2000/svg"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d={
                  isMobileOpen
                    ? "M6 18L18 6M6 6l12 12"
                    : "M4 6h16M4 12h16M4 18h16"
                }
              />
            </svg>
          </button>

          <div className="flex items-center gap-2">
            <span className="font-semibold text-[15px] text-gray-800 hidden sm:inline-block">
              小灵控制台
            </span>
            {ENABLE_ENV_SWITCHER && (
              <span
                className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-bold border ${envBadgeCls}`}
                title={`当前后端环境: ${currentProfile.name} (${currentProfile.apiBaseUrl})`}
              >
                <span className={`w-1.5 h-1.5 rounded-full ${envDotCls}`} />
                {currentProfile.name}
              </span>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3">
          {/* 用户下拉菜单 */}
          <div className="relative" ref={dropdownRef}>
            <button
              onClick={() => setUserDropdownOpen(!userDropdownOpen)}
              className="flex items-center gap-3 p-1.5 rounded-xl hover:bg-gray-100 transition cursor-pointer"
            >
              <div className="w-8 h-8 rounded-full bg-brand-500 text-white flex items-center justify-center font-bold text-xs shrink-0 overflow-hidden shadow-sm">
                {avatarText}
              </div>
              <div className="hidden md:flex flex-col text-left max-w-[200px]">
                <span className="text-sm font-medium text-gray-700 truncate" title={userEmail}>
                  {userEmail || "管理员"}
                </span>
                <span className="text-xs text-brand-500 font-semibold">
                  Administrator
                </span>
              </div>
              <svg
                className={`w-4 h-4 text-gray-400 transition-transform ${
                  userDropdownOpen ? "rotate-180" : ""
                }`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M19 9l-7 7-7-7"
                />
              </svg>
            </button>

            {userDropdownOpen && (
              <div className="absolute right-0 mt-2 w-60 rounded-xl border border-gray-200 bg-white py-2 shadow-lg z-50">
                <div className="px-4 py-2 border-b border-gray-100">
                  <p className="text-xs text-gray-500">当前已登录企业账号</p>
                  <p className="text-sm font-medium text-gray-800 truncate font-mono mt-0.5" title={userEmail}>
                    {userEmail || "管理员"}
                  </p>
                </div>
                <button
                  onClick={handleLogout}
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-red-600 hover:bg-red-50 text-left transition cursor-pointer"
                >
                  <svg
                    className="w-4 h-4"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth={2}
                      d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1"
                    />
                  </svg>
                  退出登录
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
};

export default AppHeader;

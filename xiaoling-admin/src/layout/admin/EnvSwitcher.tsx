import React, { useState, useRef, useEffect } from "react";
import { createPortal } from "react-dom";
import {
  getCurrentEnv,
  getCurrentEnvProfile,
  ENV_PROFILES,
  VoiceAiEnv,
  switchEnvironment,
} from "../../config/envConfig";
import { ConfirmModal } from "../../components/ui/modal";

interface EnvSwitcherProps {
  expanded?: boolean;
}

export const EnvSwitcher: React.FC<EnvSwitcherProps> = ({ expanded = true }) => {
  const currentEnv = getCurrentEnv();
  const currentProfile = getCurrentEnvProfile();
  const [isOpen, setIsOpen] = useState(false);
  const [pendingEnv, setPendingEnv] = useState<VoiceAiEnv | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // 点击外部自动关闭下拉菜单
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setIsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, []);

  const handleSelectEnv = (targetEnv: VoiceAiEnv) => {
    setIsOpen(false);
    if (targetEnv === currentEnv) return;
    setPendingEnv(targetEnv);
  };

  const handleConfirmSwitch = () => {
    if (!pendingEnv) return;
    const target = pendingEnv;
    setPendingEnv(null);
    switchEnvironment(target);
  };

  const pendingProfile = pendingEnv ? ENV_PROFILES[pendingEnv] : null;

  const isPrd = currentEnv === "prd";
  const isLocal = currentEnv === "local";

  const getEnvBadgeColorClass = (envKey: VoiceAiEnv, isSelected: boolean) => {
    if (envKey === "prd") {
      return isSelected
        ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
        : "text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700/60";
    }
    if (envKey === "local") {
      return isSelected
        ? "bg-sky-50 text-sky-800 dark:bg-sky-950/40 dark:text-sky-300"
        : "text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700/60";
    }
    return isSelected
      ? "bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
      : "text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700/60";
  };

  const getEnvDotColorClass = (envKey: VoiceAiEnv) => {
    if (envKey === "prd") return "bg-emerald-500";
    if (envKey === "local") return "bg-sky-500";
    return "bg-amber-500";
  };

  const getTriggerClass = () => {
    if (isPrd) {
      return "bg-emerald-50/70 hover:bg-emerald-100/70 border-emerald-300 text-emerald-800 dark:bg-emerald-950/30 dark:border-emerald-800 dark:text-emerald-300";
    }
    if (isLocal) {
      return "bg-sky-50/70 hover:bg-sky-100/70 border-sky-300 text-sky-800 dark:bg-sky-950/30 dark:border-sky-800 dark:text-sky-300";
    }
    return "bg-amber-50/70 hover:bg-amber-100/70 border-amber-300 text-amber-800 dark:bg-amber-950/30 dark:border-amber-800 dark:text-amber-300";
  };

  const getTriggerDotClass = () => {
    if (isPrd) return "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.5)]";
    if (isLocal) return "bg-sky-500 shadow-[0_0_6px_rgba(14,165,233,0.5)]";
    return "bg-amber-500 shadow-[0_0_6px_rgba(245,158,11,0.5)]";
  };

  return (
    <div
      ref={containerRef}
      className={`relative ${
        expanded
          ? "p-3 border-t border-gray-100 dark:border-gray-800"
          : "p-2 border-t border-gray-100 dark:border-gray-800 flex justify-center"
      }`}
    >
      {/* 向上弹出的常规 Dropdown 菜单 */}
      {isOpen && (
        <div
          className={`absolute z-50 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-xl shadow-xl p-1.5 min-w-[160px] ${
            expanded
              ? "bottom-full left-3 right-3 mb-1.5"
              : "bottom-1 left-full ml-2"
          }`}
        >
          <div className="px-2 py-1 text-[11px] font-medium text-gray-400 dark:text-gray-500 border-b border-gray-100 dark:border-gray-700/60 mb-1">
            选择运行环境
          </div>

          {(["dev", "prd", "local"] as VoiceAiEnv[]).map((envKey) => {
            const profile = ENV_PROFILES[envKey];
            const isSelected = currentEnv === envKey;

            return (
              <button
                key={envKey}
                type="button"
                onClick={() => handleSelectEnv(envKey)}
                className={`w-full flex items-center justify-between px-2.5 py-2 rounded-lg text-[13px] font-medium transition cursor-pointer text-left ${getEnvBadgeColorClass(
                  envKey,
                  isSelected
                )}`}
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${getEnvDotColorClass(
                      envKey
                    )}`}
                  />
                  <span>{profile.name}</span>
                </div>

                {isSelected && (
                  <svg
                    className={`w-4 h-4 shrink-0 ${
                      envKey === "prd"
                        ? "text-emerald-600"
                        : envKey === "local"
                        ? "text-sky-600"
                        : "text-amber-600"
                    }`}
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth={2.5}
                      d="M5 13l4 4L19 7"
                    />
                  </svg>
                )}
              </button>
            );
          })}
        </div>
      )}

      {/* 触发器 (Trigger) */}
      {expanded ? (
        <button
          type="button"
          onClick={() => setIsOpen((prev) => !prev)}
          className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-[13px] font-medium transition border cursor-pointer select-none ${getTriggerClass()}`}
          title="点击切换运行环境"
        >
          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-full shrink-0 animate-pulse ${getTriggerDotClass()}`}
            />
            <span className="font-semibold">{currentProfile.name}</span>
          </div>

          <svg
            className={`w-4 h-4 transition-transform duration-200 text-gray-500 dark:text-gray-400 ${
              isOpen ? "rotate-180" : ""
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
      ) : (
        /* 折叠收起状态 */
        <button
          type="button"
          onClick={() => setIsOpen((prev) => !prev)}
          className={`w-9 h-9 rounded-xl flex items-center justify-center transition border cursor-pointer ${
            isPrd
              ? "bg-emerald-50 hover:bg-emerald-100 border-emerald-300 text-emerald-700 dark:bg-emerald-950/40 dark:border-emerald-800 dark:text-emerald-300"
              : isLocal
              ? "bg-sky-50 hover:bg-sky-100 border-sky-300 text-sky-700 dark:bg-sky-950/40 dark:border-sky-800 dark:text-sky-300"
              : "bg-amber-50 hover:bg-amber-100 border-amber-300 text-amber-700 dark:bg-amber-950/40 dark:border-amber-800 dark:text-amber-300"
          }`}
          title={`当前环境: ${currentProfile.name} (点击切换)`}
        >
          <span
            className={`w-2.5 h-2.5 rounded-full animate-pulse ${
              isPrd ? "bg-emerald-500" : isLocal ? "bg-sky-500" : "bg-amber-500"
            }`}
          />
        </button>
      )}

      {pendingProfile &&
        createPortal(
          <ConfirmModal
            isOpen={Boolean(pendingEnv)}
            onClose={() => setPendingEnv(null)}
            onConfirm={handleConfirmSwitch}
            variant="primary"
            title="确认切换运行环境？"
            confirmText="确认切换"
            description={
              <>
                即将从{" "}
                <span className="font-semibold text-gray-800 dark:text-white">
                  {currentProfile.name}
                </span>{" "}
                切换至{" "}
                <span className="font-semibold text-brand-600 dark:text-brand-400">
                  {pendingProfile.name}
                </span>
                （<span className="font-mono text-[12px]">{pendingProfile.apiBaseUrl}</span>）。
                切换环境将清空本地会话缓存与凭据，并重定向至登录页。
              </>
            }
          />,
          document.body,
        )}
    </div>
  );
};

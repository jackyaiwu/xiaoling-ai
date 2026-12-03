import Badge from "../../../../components/ui/badge/Badge";
import Label from "../../../../components/form/Label";
import { WakewordModelState } from "../core/wakewordEngine";

const WAKEWORD_BADGE_COLORS: Record<
  WakewordModelState["status"],
  "success" | "primary" | "warning" | "error" | "light"
> = {
  listening: "success",
  paused_in_call: "warning",
  ready: "primary",
  downloading: "primary",
  initializing: "primary",
  idle: "light",
  disabled: "light",
  error: "error",
};

function getWakewordBadgeText(state: WakewordModelState): string {
  switch (state.status) {
    case "listening":
      return state.audioSuspended ? "点击页面激活" : "待机监听中";
    case "paused_in_call":
      return "通话暂停中";
    case "downloading":
    case "initializing":
      return `${state.progress}%`;
    case "ready":
      return "模型就绪";
    case "disabled":
      return "已禁用";
    case "idle":
      return "准备中";
    default:
      return "加载异常";
  }
}

interface WakewordCardProps {
  wakewordState: WakewordModelState;
  wakewordEnabled: boolean;
  onToggleWakewordEnabled: (enabled: boolean) => void;
  onReloadModel: () => void;
}

export default function WakewordCard({
  wakewordState,
  wakewordEnabled,
  onToggleWakewordEnabled,
  onReloadModel,
}: WakewordCardProps) {
  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-800 dark:bg-white/[0.03] space-y-3.5">
      <div className="flex items-center justify-between border-b border-gray-100 dark:border-gray-800 pb-3">
        <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
          离线语音唤醒 (本地模型)
        </h3>
        <Badge
          color={
            wakewordState.status === "listening" && wakewordState.audioSuspended
              ? "warning"
              : WAKEWORD_BADGE_COLORS[wakewordState.status]
          }
        >
          {getWakewordBadgeText(wakewordState)}
        </Badge>
      </div>

      <div className="p-3 rounded-xl bg-gray-50 dark:bg-gray-800/60 border border-gray-200/60 dark:border-gray-700/60 space-y-2">
        <div className="flex items-center justify-between text-[12px]">
          <span className="text-gray-600 dark:text-gray-300 font-medium truncate">
            {wakewordState.statusText}
          </span>
          <button
            type="button"
            onClick={onReloadModel}
            className="text-[11.5px] text-brand-600 hover:underline dark:text-brand-400 shrink-0 cursor-pointer"
            title="清除 IndexedDB 缓存并重新从服务器拉取模型文件"
          >
            重新加载模型
          </button>
        </div>
        <div className="w-full h-1.5 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
          {wakewordState.status === "listening" && !wakewordState.audioSuspended ? (
            <div
              className="h-full bg-emerald-500 transition-all duration-100"
              style={{ width: `${Math.max(4, wakewordState.micLevel ?? 0)}%` }}
            />
          ) : (
            <div
              className={`h-full transition-all duration-300 ${
                wakewordState.audioSuspended ? "bg-amber-400" : "bg-brand-500"
              }`}
              style={{ width: `${wakewordState.progress}%` }}
            />
          )}
        </div>
        {wakewordState.lastDetectedWord && (
          <div className="text-[11.5px] text-emerald-600 dark:text-emerald-400 font-medium">
            最近唤醒：[{wakewordState.lastDetectedTime}] “
            {wakewordState.lastDetectedWord}”
          </div>
        )}
      </div>

      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <Label className="text-[12.5px] mb-0">启用麦克风离线唤醒监听</Label>
          <select
            value={wakewordEnabled ? "true" : "false"}
            onChange={(e) => onToggleWakewordEnabled(e.target.value === "true")}
            className="h-8 rounded-lg border border-gray-200 bg-white px-2.5 text-[12.5px] text-gray-800 dark:border-gray-700 dark:bg-gray-900 dark:text-white"
          >
            <option value="true">开启 (唤醒词：你好小智)</option>
            <option value="false">禁用</option>
          </select>
        </div>
      </div>
    </div>
  );
}

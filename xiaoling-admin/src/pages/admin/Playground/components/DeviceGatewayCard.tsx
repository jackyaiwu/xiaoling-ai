import Badge from "../../../../components/ui/badge/Badge";
import Input from "../../../../components/form/input/InputField";
import Label from "../../../../components/form/Label";
import { AgentItem } from "../../../../services/aiService";
import { DictItem } from "../../../../services/dictService";
import { generateRandomMac } from "../core/esp32Protocol";
import { PlaygroundConnState } from "../types";

const CONN_BADGE_COLORS: Record<
  PlaygroundConnState,
  "success" | "warning" | "primary" | "light"
> = {
  connected: "success",
  waiting_activation: "warning",
  connecting: "primary",
  disconnected: "light",
};

function getConnBadgeLabel(
  connState: PlaygroundConnState,
  activationCode: string | null,
): string {
  switch (connState) {
    case "connected":
      return "已连接";
    case "waiting_activation":
      return `待绑定 [${activationCode}]`;
    case "connecting":
      return "连接中...";
    default:
      return "未连接";
  }
}

interface DeviceGatewayCardProps {
  connState: PlaygroundConnState;
  activationCode: string | null;
  agents: AgentItem[];
  selfBindAgentId: string;
  onChangeSelfBindAgentId: (id: string) => void;
  isSelfBinding: boolean;
  onQuickSelfBind: () => void;
  deviceMac: string;
  onChangeDeviceMac: (mac: string) => void;
  clientId: string;
  onChangeClientId: (cid: string) => void;
  clientDicts: DictItem[];
  deviceName: string;
  onChangeDeviceName: (name: string) => void;
  otaUrl: string;
  onChangeOtaUrl: (url: string) => void;
  assignedWsUrl: string;
  assignedVisionUrl: string;
  visionToken: string;
}

function maskWsUrlForDisplay(rawUrl: string): string {
  if (!rawUrl) return "";
  try {
    const parsed = new URL(rawUrl);
    for (const key of Array.from(parsed.searchParams.keys())) {
      const low = key.toLowerCase();
      if (low === "authorization" || low === "token" || low === "access_token") {
        parsed.searchParams.set(key, low === "authorization" ? "Bearer ***" : "***");
      }
    }
    return parsed.toString();
  } catch {
    return rawUrl.replace(/(authorization|access_token|token)=[^&]+/gi, "$1=***");
  }
}

export default function DeviceGatewayCard({
  connState,
  activationCode,
  agents,
  selfBindAgentId,
  onChangeSelfBindAgentId,
  isSelfBinding,
  onQuickSelfBind,
  deviceMac,
  onChangeDeviceMac,
  clientId,
  onChangeClientId,
  clientDicts,
  deviceName,
  onChangeDeviceName,
  otaUrl,
  onChangeOtaUrl,
  assignedWsUrl,
  assignedVisionUrl,
  visionToken,
}: DeviceGatewayCardProps) {
  const isEditable = connState === "disconnected";

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-800 dark:bg-white/[0.03] space-y-4">
      <div className="flex items-center justify-between border-b border-gray-100 dark:border-gray-800 pb-3">
        <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
          虚拟 ESP32 设备与网关
        </h3>
        <Badge color={CONN_BADGE_COLORS[connState]}>
          {getConnBadgeLabel(connState, activationCode)}
        </Badge>
      </div>

      {connState === "waiting_activation" && activationCode && (
        <div className="p-3.5 rounded-xl bg-amber-50/90 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/70 space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-[12.5px] font-semibold text-amber-800 dark:text-amber-300">
              🔑 6 位配对验证码
            </span>
            <span className="font-mono text-[15px] font-bold tracking-widest px-2.5 py-0.5 rounded bg-white dark:bg-gray-900 text-amber-600 dark:text-amber-400 border border-amber-300 dark:border-amber-700">
              {activationCode}
            </span>
          </div>
          <p className="text-[12px] text-amber-700 dark:text-amber-400">
            正在以 2.5s 间隔轮询 <code className="font-mono">/dev/ota/activate</code>
            ，可在下方直接选择智能体一键完成绑定：
          </p>
          <div className="space-y-2">
            <select
              value={selfBindAgentId}
              onChange={(e) => onChangeSelfBindAgentId(e.target.value)}
              className="w-full h-9 rounded-lg border border-amber-300 dark:border-amber-700 bg-white dark:bg-gray-900 px-2.5 text-[12.5px] text-gray-800 dark:text-white outline-none truncate"
            >
              {agents.map((ag) => (
                <option key={ag.id} value={ag.id}>
                  {ag.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={onQuickSelfBind}
              disabled={isSelfBinding}
              className="w-full h-9 inline-flex items-center justify-center rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-[12.5px] font-medium transition disabled:opacity-50 cursor-pointer"
            >
              {isSelfBinding ? "绑定中..." : "⚡ 一键绑定激活"}
            </button>
          </div>
        </div>
      )}

      <div className="space-y-3">
        <div>
          <div className="flex items-center justify-between mb-1">
            <Label className="text-[12px] mb-0">设备 MAC (Device-Id) *</Label>
            <button
              type="button"
              disabled={!isEditable}
              onClick={() => onChangeDeviceMac(generateRandomMac())}
              className="text-[11.5px] font-medium text-brand-600 hover:text-brand-700 dark:text-brand-400 disabled:opacity-40 cursor-pointer"
            >
              🎲 随机生成新 MAC
            </button>
          </div>
          <Input
            value={deviceMac}
            onChange={(e) => onChangeDeviceMac(e.target.value)}
            disabled={!isEditable}
            placeholder="AA:BB:CC:DD:EE:FF"
            className="font-mono text-[13px]"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label className="text-[12px]">客户端标识 (Client-Id) *</Label>
            <input
              type="text"
              value={clientId}
              onChange={(e) => onChangeClientId(e.target.value)}
              disabled={!isEditable}
              list="esp32-client-id-list"
              placeholder="如: Public"
              className="h-11 w-full rounded-lg border border-gray-300 bg-transparent px-4 py-2.5 text-[12.5px] font-mono text-gray-800 shadow-theme-xs placeholder:text-gray-400 focus:border-brand-300 focus:outline-hidden focus:ring-3 focus:ring-brand-500/10 disabled:opacity-50 dark:border-gray-700 dark:bg-gray-900 dark:text-white/90"
            />
            <datalist id="esp32-client-id-list">
              {clientDicts.map((c) => (
                <option key={c.id} value={c.item_code} />
              ))}
              <option value="Public" />
            </datalist>
          </div>
          <div>
            <Label className="text-[12px]">板卡型号 (Board Type)</Label>
            <Input
              value={deviceName}
              onChange={(e) => onChangeDeviceName(e.target.value)}
              disabled={!isEditable}
              placeholder="ESP32-S3-BOX-3"
              className="text-[12.5px]"
            />
          </div>
        </div>

        <div>
          <Label className="text-[12px]">OTA 探测地址 (/dev/ota) *</Label>
          <Input
            value={otaUrl}
            onChange={(e) => onChangeOtaUrl(e.target.value)}
            disabled={!isEditable}
            placeholder="http://127.0.0.1:8010/dev/ota"
            className="font-mono text-[12px]"
          />
        </div>

        {assignedWsUrl && (
          <div className="p-2.5 rounded-xl bg-gray-50 dark:bg-gray-800/60 border border-gray-200/60 dark:border-gray-700/60 space-y-1 text-[11.5px]">
            <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
              <span>下发 WS 通道:</span>
              <span
                className="font-mono text-gray-700 dark:text-gray-300 truncate max-w-[210px]"
                title={maskWsUrlForDisplay(assignedWsUrl)}
              >
                {maskWsUrlForDisplay(assignedWsUrl)}
              </span>
            </div>
            {assignedVisionUrl && (
              <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                <span>视觉理解端点:</span>
                <span
                  className="font-mono text-gray-700 dark:text-gray-300 truncate max-w-[210px]"
                  title={assignedVisionUrl}
                >
                  {assignedVisionUrl} {visionToken ? "(已授令牌)" : ""}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

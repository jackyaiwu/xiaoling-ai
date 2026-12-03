import { useState, useCallback } from "react";
import { BoundDevice, deviceService } from "../services/deviceService";
import { AgentItem, pickDefaultAgentId } from "../services/aiService";
import { getErrorMessage } from "../services/apiClient";
import { FeedbackMessage } from "./useFeedback";

interface UseDeviceActionsOptions {
  agents: AgentItem[];
  onRefresh: () => Promise<void> | void;
  setFeedback: (msg: FeedbackMessage | null) => void;
}

/**
 * 设备列表页的设备启停切换与解绑物理删除确认动作
 */
export function useDeviceActions({
  agents,
  onRefresh,
  setFeedback,
}: UseDeviceActionsOptions) {
  const [deviceToUnbind, setDeviceToUnbind] = useState<string | null>(null);

  const handleUnbind = useCallback((targetDeviceId: string) => {
    setDeviceToUnbind(targetDeviceId);
  }, []);

  const confirmUnbind = useCallback(async () => {
    if (!deviceToUnbind) return;
    const targetDeviceId = deviceToUnbind;
    setDeviceToUnbind(null);

    try {
      await deviceService.unbindDevice(targetDeviceId);
      setFeedback({
        variant: "success",
        title: "解绑成功",
        message: `设备 ${targetDeviceId} 及其历史会话与通知记录已彻底删除`,
      });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({
        variant: "error",
        title: "解绑失败",
        message: getErrorMessage(err, "解绑操作未完成"),
      });
    }
  }, [deviceToUnbind, onRefresh, setFeedback]);

  const handleToggleActive = useCallback(
    async (d: BoundDevice) => {
      const resolvedAgentId = d.agent_id || pickDefaultAgentId(agents);
      if (!resolvedAgentId) {
        setFeedback({
          variant: "error",
          title: "切换状态失败",
          message: "设备尚未分配有效智能体，请先在编辑中绑定智能体",
        });
        return;
      }
      try {
        await deviceService.bindDevice({
          device_id: d.device_id,
          client_id: d.client_id,
          name: d.name,
          agent_id: resolvedAgentId,
          is_active: d.is_active === false,
        });
        await onRefresh();
      } catch (err: unknown) {
        setFeedback({
          variant: "error",
          title: "切换状态失败",
          message: getErrorMessage(err, "未能更新设备状态"),
        });
      }
    },
    [agents, onRefresh, setFeedback],
  );

  return {
    deviceToUnbind,
    setDeviceToUnbind,
    handleUnbind,
    confirmUnbind,
    handleToggleActive,
  };
}

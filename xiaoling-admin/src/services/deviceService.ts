import { apiFetch, PageData } from "./apiClient";

export interface BoundDevice {
  device_id: string;
  client_id?: string;
  board_type?: string;
  name: string;
  last_ip?: string;
  last_active_at?: string | number;
  is_active?: boolean;
  is_online?: boolean;
  agent_id?: string | null;
  agent_name?: string;
  agent_code?: string;
}

export interface PendingDevice {
  device_id: string;
  bind_code: string;
  client_id?: string;
  board_type?: string;
  last_ip?: string;
  created_at?: string | number;
  is_online?: boolean;
}

export interface DeviceNotification {
  id: string;
  device_id: string;
  category: string;
  message: string;
  status: "pending" | "sent" | "failed";
  created_at: number;
  device_name?: string;
  device_client_id?: string;
}

export interface DevicePageResponse<T> extends PageData<T> {
  require_bind: boolean;
}

export const deviceService = {
  async listBoundDevices(
    page = 1,
    size = 20,
    search?: string,
  ): Promise<DevicePageResponse<BoundDevice>> {
    const q = new URLSearchParams({
      scope: "bound",
      page: String(page),
      size: String(size),
    });
    if (search && search.trim()) q.set("search", search.trim());
    return apiFetch<DevicePageResponse<BoundDevice>>(
      `/adm/devices?${q.toString()}`,
      { method: "GET" },
    );
  },

  async listPendingDevices(
    page = 1,
    size = 20,
    search?: string,
  ): Promise<DevicePageResponse<PendingDevice>> {
    const q = new URLSearchParams({
      scope: "pending",
      page: String(page),
      size: String(size),
    });
    if (search && search.trim()) q.set("search", search.trim());
    return apiFetch<DevicePageResponse<PendingDevice>>(
      `/adm/devices?${q.toString()}`,
      { method: "GET" },
    );
  },

  async bindDevice(params: {
    bind_code?: string;
    device_id?: string;
    client_id?: string;
    name?: string;
    agent_id: string;
    is_active?: boolean;
  }): Promise<{ device: BoundDevice }> {
    return apiFetch<{ device: BoundDevice }>("/adm/devices/bind", {
      method: "POST",
      body: JSON.stringify(params),
    });
  },

  async unbindDevice(deviceId: string): Promise<{ device_id: string }> {
    return apiFetch<{ device_id: string }>(
      `/adm/devices/${encodeURIComponent(deviceId)}`,
      { method: "DELETE" },
    );
  },

  async rejectDevice(deviceId: string): Promise<{ device_id: string }> {
    return apiFetch<{ device_id: string }>(
      `/adm/devices/${encodeURIComponent(deviceId)}/reject`,
      { method: "POST" },
    );
  },

  async listNotifications(params?: {
    page?: number;
    size?: number;
    device_id?: string;
    status?: string;
  }): Promise<PageData<DeviceNotification>> {
    const q = new URLSearchParams({
      page: String(params?.page ?? 1),
      size: String(params?.size ?? 20),
    });
    if (params?.device_id) q.set("device_id", params.device_id);
    if (params?.status) q.set("status", params.status);
    return apiFetch<PageData<DeviceNotification>>(
      `/adm/devices/notifications?${q.toString()}`,
      { method: "GET" },
    );
  },

  async resendNotification(
    notificationId: string,
  ): Promise<{ notification_id: string; device_id: string; status: string }> {
    return apiFetch<{ notification_id: string; device_id: string; status: string }>(
      `/adm/devices/notifications/${encodeURIComponent(notificationId)}/resend`,
      { method: "POST" },
    );
  },

  async reassignDevices(
    deviceIds: string[],
    targetAgentId: string,
  ): Promise<{ count: number }> {
    return apiFetch<{ count: number }>("/adm/devices/reassign", {
      method: "POST",
      body: JSON.stringify({
        device_ids: deviceIds,
        target_agent_id: targetAgentId,
      }),
    });
  },

  async transferAgentDevices(
    sourceAgentId: string,
    targetAgentId: string,
  ): Promise<{ count: number }> {
    return apiFetch<{ count: number }>("/adm/devices/transfer-agent", {
      method: "POST",
      body: JSON.stringify({
        source_agent_id: sourceAgentId,
        target_agent_id: targetAgentId,
      }),
    });
  },
};

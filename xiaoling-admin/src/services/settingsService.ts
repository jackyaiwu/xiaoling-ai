import { apiFetch, PageData } from "./apiClient";

export interface SystemSettingItem {
  key: string;
  value: any;
  description?: string;
  is_active?: boolean;
  updated_at?: string;
}

export const settingsService = {
  async listSettings(
    page = 1,
    size = 20,
    search?: string,
  ): Promise<PageData<SystemSettingItem>> {
    const q = new URLSearchParams({
      page: String(page),
      size: String(size),
    });
    if (search && search.trim()) {
      q.set("search", search.trim());
    }
    return apiFetch<PageData<SystemSettingItem>>(
      `/adm/settings?${q.toString()}`,
      { method: "GET" },
    );
  },

  async createSetting(payload: {
    key: string;
    value: any;
    description?: string;
    is_active?: boolean;
  }): Promise<{ setting: SystemSettingItem }> {
    return apiFetch<{ setting: SystemSettingItem }>("/adm/settings", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateSetting(
    key: string,
    payload: { new_key?: string; value?: any; description?: string; is_active?: boolean },
  ): Promise<{ setting: SystemSettingItem }> {
    return apiFetch<{ setting: SystemSettingItem }>(
      `/adm/settings/${encodeURIComponent(key)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  async deleteSetting(key: string): Promise<{ deleted_key: string }> {
    return apiFetch<{ deleted_key: string }>(
      `/adm/settings/${encodeURIComponent(key)}`,
      {
        method: "DELETE",
      },
    );
  },
};

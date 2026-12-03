import { apiFetch, PageData } from "./apiClient";

export interface DictItem {
  id: string;
  dict_type: string;
  item_code: string;
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export const dictService = {
  /**
   * 按分类编码分页检索通用字典项列表 (严格按 dict_type, item_code ASC 排序)
   */
  async listDictItems(params?: {
    type?: string;
    activeOnly?: boolean;
    search?: string;
    page?: number;
    size?: number;
  }): Promise<PageData<DictItem>> {
    const q = new URLSearchParams({
      page: String(params?.page ?? 1),
      size: String(params?.size ?? 20),
      active_only: String(params?.activeOnly ?? true),
    });
    if (params?.type) q.set("type", params.type);
    if (params?.search && params.search.trim()) {
      q.set("search", params.search.trim());
    }
    return apiFetch<PageData<DictItem>>(
      `/adm/dict/items?${q.toString()}`,
      { method: "GET" },
    );
  },

  /**
   * 新增字典枚举项 (极简设计: 仅 dict_type, item_code, is_active)
   */
  async createDictItem(payload: {
    dict_type: string;
    item_code: string;
    is_active?: boolean;
  }): Promise<{ item: DictItem }> {
    return apiFetch<{ item: DictItem }>("/adm/dict/items", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /**
   * 更新字典枚举项
   */
  async updateDictItem(
    itemId: string,
    payload: {
      item_code?: string;
      is_active?: boolean;
    },
  ): Promise<{ item: DictItem }> {
    return apiFetch<{ item: DictItem }>(`/adm/dict/items/${encodeURIComponent(itemId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /**
   * 删除字典枚举项
   */
  async deleteDictItem(
    itemId: string,
  ): Promise<{ item_id: string }> {
    return apiFetch<{ item_id: string }>(`/adm/dict/items/${encodeURIComponent(itemId)}`, {
      method: "DELETE",
    });
  },
};

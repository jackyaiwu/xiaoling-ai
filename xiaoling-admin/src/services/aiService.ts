import { apiFetch, PageData } from "./apiClient";

export interface AgentModelBindingItem {
  provider_id: string;
  name: string;
  is_local: boolean;
  model_type_id?: string | null;
  model_type: string;
  provider_brand_id?: string | null;
  brand_name?: string | null;
  api_protocol_id?: string | null;
  api_protocol?: string | null;
  model_name: string;
  is_active: boolean;
  is_default: boolean;
}

export interface AgentModelBindingInput {
  provider_id: string;
  is_default: boolean;
}

export type McpTransportType = "streamable-http" | "sse" | "stdio";

export interface AgentBoundToolItem {
  tool_id: string;
  name: string;
  transport: McpTransportType | string;
}

export interface McpToolItem {
  id: string;
  name: string;
  transport: McpTransportType | string;
  endpoint_url: string;
  auth_token: string;
  config_payload?: Record<string, unknown>;
  is_active: boolean;
  agents: ProviderBoundAgentItem[];
}

export interface McpToolCreatePayload {
  name: string;
  transport: McpTransportType;
  endpoint_url?: string;
  auth_token?: string;
  config_payload?: Record<string, unknown>;
  is_active?: boolean;
}

export interface McpToolUpdatePayload {
  name?: string;
  transport?: McpTransportType;
  endpoint_url?: string;
  auth_token?: string;
  config_payload?: Record<string, unknown>;
  is_active?: boolean;
}

export interface McpToolTestPayload {
  tool_id?: string | null;
  transport: McpTransportType;
  endpoint_url?: string;
  auth_token?: string;
  config_payload?: Record<string, unknown>;
}

export interface AgentItem {
  id: string;
  agent_code: string;
  name: string;
  system_prompt: string;
  welcome_msg: string;
  is_active: boolean;
  models: AgentModelBindingItem[];
  tools: AgentBoundToolItem[];
}

export interface ProviderBoundAgentItem {
  agent_id: string;
  agent_code: string;
  name: string;
  is_active: boolean;
}

export interface ModelProviderItem {
  id: string;
  name: string;
  model_type_id: string;
  model_type: "vad" | "asr" | "llm" | "tts" | "s2s" | "vlm" | string;
  provider_brand_id?: string | null;
  brand_name?: string | null;
  api_protocol_id?: string | null;
  api_protocol?: string | null;
  model_name: string;
  is_local: boolean;
  api_url: string;
  api_key: string;
  is_active: boolean;
  config_payload: Record<string, unknown>;
  agents: ProviderBoundAgentItem[];
}

export interface ProviderCreatePayload {
  name: string;
  is_local: boolean;
  model_type_id: string;
  provider_brand_id?: string | null;
  api_protocol_id?: string | null;
  model_name?: string;
  api_url?: string;
  api_key?: string;
  config_payload?: Record<string, unknown>;
  is_active?: boolean;
}

export interface ProviderUpdatePayload {
  name?: string;
  is_local?: boolean;
  model_type_id?: string;
  provider_brand_id?: string | null;
  api_protocol_id?: string | null;
  model_name?: string;
  api_url?: string;
  api_key?: string;
  config_payload?: Record<string, unknown>;
  is_active?: boolean;
}

export interface ProviderTestPayload {
  provider_id?: string | null;
  is_local?: boolean;
  name?: string;
  model_type_id: string;
  provider_brand_id?: string | null;
  api_protocol_id?: string | null;
  model_name?: string;
  api_url?: string;
  api_key?: string;
  config_payload?: Record<string, unknown>;
}

export interface AgentCreatePayload {
  agent_code: string;
  name: string;
  system_prompt?: string;
  welcome_msg?: string;
  is_active?: boolean;
}

export interface AgentUpdatePayload {
  agent_code?: string;
  name?: string;
  system_prompt?: string;
  welcome_msg?: string;
  is_active?: boolean;
}

export function pickActiveAgents(list: AgentItem[]): AgentItem[] {
  const active = list.filter((a) => a.is_active);
  return active.length > 0 ? active : list;
}

export function pickDefaultAgentId(list: AgentItem[]): string {
  if (list.length === 0) return "";
  const preferred = list.find((a) => a.agent_code === "default-local");
  return preferred ? preferred.id : list[0].id;
}

export const aiService = {
  async listAgents(params?: {
    page?: number;
    size?: number;
    search?: string;
    activeOnly?: boolean;
  }): Promise<PageData<AgentItem>> {
    const q = new URLSearchParams({
      page: String(params?.page ?? 1),
      size: String(params?.size ?? 20),
    });
    if (params?.search && params.search.trim()) {
      q.set("search", params.search.trim());
    }
    if (params?.activeOnly !== undefined) {
      q.set("active_only", String(params.activeOnly));
    }
    return apiFetch<PageData<AgentItem>>(`/adm/ai/agents?${q.toString()}`, {
      method: "GET",
    });
  },

  async createAgent(
    payload: AgentCreatePayload,
  ): Promise<{ agent: AgentItem }> {
    return apiFetch<{ agent: AgentItem }>("/adm/ai/agents", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateAgent(
    agentId: string,
    payload: AgentUpdatePayload,
  ): Promise<{ agent: AgentItem }> {
    return apiFetch<{ agent: AgentItem }>(
      `/adm/ai/agents/${encodeURIComponent(agentId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  async updateAgentModels(
    agentId: string,
    models: AgentModelBindingInput[],
  ): Promise<{ agent: AgentItem }> {
    return apiFetch<{ agent: AgentItem }>(
      `/adm/ai/agents/${encodeURIComponent(agentId)}/models`,
      {
        method: "PUT",
        body: JSON.stringify({ models }),
      },
    );
  },

  async updateAgentTools(
    agentId: string,
    toolIds: string[],
  ): Promise<{ agent: AgentItem }> {
    return apiFetch<{ agent: AgentItem }>(
      `/adm/ai/agents/${encodeURIComponent(agentId)}/tools`,
      {
        method: "PUT",
        body: JSON.stringify({ tool_ids: toolIds }),
      },
    );
  },

  async deleteAgent(agentId: string): Promise<{ agent_id: string }> {
    return apiFetch<{ agent_id: string }>(
      `/adm/ai/agents/${encodeURIComponent(agentId)}`,
      {
        method: "DELETE",
      },
    );
  },

  async listProviders(params?: {
    page?: number;
    size?: number;
    modelTypeId?: string;
    activeOnly?: boolean;
    search?: string;
  }): Promise<PageData<ModelProviderItem>> {
    const q = new URLSearchParams({
      page: String(params?.page ?? 1),
      size: String(params?.size ?? 20),
      active_only: String(params?.activeOnly ?? false),
    });
    if (params?.modelTypeId) q.set("model_type_id", params.modelTypeId);
    if (params?.search && params.search.trim()) {
      q.set("search", params.search.trim());
    }
    return apiFetch<PageData<ModelProviderItem>>(
      `/adm/ai/providers?${q.toString()}`,
      { method: "GET" },
    );
  },

  async createProvider(
    payload: ProviderCreatePayload,
  ): Promise<{ provider: ModelProviderItem }> {
    return apiFetch<{ provider: ModelProviderItem }>("/adm/ai/providers", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateProvider(
    providerId: string,
    payload: ProviderUpdatePayload,
  ): Promise<{ provider: ModelProviderItem }> {
    return apiFetch<{ provider: ModelProviderItem }>(
      `/adm/ai/providers/${encodeURIComponent(providerId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  async updateProviderAgents(
    providerId: string,
    agentIds: string[],
  ): Promise<{ provider: ModelProviderItem }> {
    return apiFetch<{ provider: ModelProviderItem }>(
      `/adm/ai/providers/${encodeURIComponent(providerId)}/agents`,
      {
        method: "PUT",
        body: JSON.stringify({ agent_ids: agentIds }),
      },
    );
  },

  async deleteProvider(providerId: string): Promise<{ provider_id: string }> {
    return apiFetch<{ provider_id: string }>(
      `/adm/ai/providers/${encodeURIComponent(providerId)}`,
      {
        method: "DELETE",
      },
    );
  },

  async testProvider(
    payload: ProviderTestPayload,
  ): Promise<{ ok: boolean; latency_ms: number; detail: string }> {
    return apiFetch<{ ok: boolean; latency_ms: number; detail: string }>(
      "/adm/ai/providers/test",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  async listMcpTools(params?: {
    page?: number;
    size?: number;
    transport?: string;
    activeOnly?: boolean;
    search?: string;
  }): Promise<PageData<McpToolItem>> {
    const q = new URLSearchParams({
      page: String(params?.page ?? 1),
      size: String(params?.size ?? 20),
      active_only: String(params?.activeOnly ?? false),
    });
    if (params?.transport) q.set("transport", params.transport);
    if (params?.search && params.search.trim()) {
      q.set("search", params.search.trim());
    }
    return apiFetch<PageData<McpToolItem>>(
      `/adm/ai/mcp-tools?${q.toString()}`,
      { method: "GET" },
    );
  },

  async createMcpTool(
    payload: McpToolCreatePayload,
  ): Promise<{ tool: McpToolItem }> {
    return apiFetch<{ tool: McpToolItem }>("/adm/ai/mcp-tools", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateMcpTool(
    toolId: string,
    payload: McpToolUpdatePayload,
  ): Promise<{ tool: McpToolItem }> {
    return apiFetch<{ tool: McpToolItem }>(
      `/adm/ai/mcp-tools/${encodeURIComponent(toolId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  async updateMcpToolAgents(
    toolId: string,
    agentIds: string[],
  ): Promise<{ tool: McpToolItem }> {
    return apiFetch<{ tool: McpToolItem }>(
      `/adm/ai/mcp-tools/${encodeURIComponent(toolId)}/agents`,
      {
        method: "PUT",
        body: JSON.stringify({ agent_ids: agentIds }),
      },
    );
  },

  async deleteMcpTool(toolId: string): Promise<{ tool_id: string }> {
    return apiFetch<{ tool_id: string }>(
      `/adm/ai/mcp-tools/${encodeURIComponent(toolId)}`,
      {
        method: "DELETE",
      },
    );
  },

  async testMcpTool(
    payload: McpToolTestPayload,
  ): Promise<{ ok: boolean; latency_ms: number; detail: string }> {
    return apiFetch<{ ok: boolean; latency_ms: number; detail: string }>(
      "/adm/ai/mcp-tools/test",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },
};

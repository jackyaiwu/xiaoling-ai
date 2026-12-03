import { apiFetch, PageData } from "./apiClient";

export interface ApiEndpointItem {
  id: string;
  endpoint: string;
  action: string;
  summary: string;
  description: string;
}

export interface RolePermissionItem {
  id?: string;
  resource: string;
  action: string;
  summary?: string;
}

export interface RoleItem {
  role_code: string;
  role_name: string;
  description?: string;
  is_system?: boolean;
  permissions?: RolePermissionItem[];
  user_count?: number;
  updated_at?: string;
}

export interface RoleAssignedUserItem {
  id: string;
  email: string;
  status: string;
}

export interface RoleListResponse {
  total: number;
  page: number;
  size: number;
  items: RoleItem[];
}

export interface RoleNameItem {
  role_code: string;
  role_name: string;
  is_system?: boolean;
}

export interface AdminUserItem {
  id: string;
  email: string;
  status: string;
  roles: string[];
  created_at?: string;
  last_login_at?: string;
}

export interface AdminUserListResponse {
  total: number;
  page: number;
  size: number;
  items: AdminUserItem[];
}

export const rbacService = {
  async listEndpoints(
    page = 1,
    size = 200,
  ): Promise<PageData<ApiEndpointItem>> {
    return apiFetch<PageData<ApiEndpointItem>>(
      `/adm/endpoints?page=${page}&size=${size}`,
      { method: "GET" },
    );
  },

  async listRoles(
    page = 1,
    size = 20,
    search?: string,
  ): Promise<RoleListResponse> {
    const params = new URLSearchParams({
      page: String(page),
      size: String(size),
    });
    if (search && search.trim()) params.set("search", search.trim());
    return apiFetch<RoleListResponse>(`/adm/roles?${params.toString()}`, {
      method: "GET",
    });
  },

  async listRoleNames(): Promise<{ roles: RoleNameItem[] }> {
    return apiFetch<{ roles: RoleNameItem[] }>("/adm/roles/names", {
      method: "GET",
    });
  },

  async createRole(payload: {
    role_code: string;
    role_name: string;
    description?: string;
    endpoint_ids: string[];
  }): Promise<{ role_code: string; role_name: string }> {
    return apiFetch<{ role_code: string; role_name: string }>("/adm/roles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateRole(
    roleCode: string,
    payload: {
      role_name?: string;
      description?: string;
      endpoint_ids?: string[];
    },
  ): Promise<{ role_code: string }> {
    return apiFetch<{ role_code: string }>(
      `/adm/roles/${encodeURIComponent(roleCode)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  async deleteRole(roleCode: string): Promise<{ deleted_role: string }> {
    return apiFetch<{ deleted_role: string }>(
      `/adm/roles/${encodeURIComponent(roleCode)}`,
      { method: "DELETE" },
    );
  },

  async listRoleUsers(roleCode: string): Promise<{
    role_code: string;
    assigned_user_ids: string[];
    users: RoleAssignedUserItem[];
  }> {
    return apiFetch<{
      role_code: string;
      assigned_user_ids: string[];
      users: RoleAssignedUserItem[];
    }>(`/adm/roles/${encodeURIComponent(roleCode)}/users`, {
      method: "GET",
    });
  },

  async updateRoleUsers(
    roleCode: string,
    userIds: string[],
  ): Promise<{ role_code: string; user_count: number }> {
    return apiFetch<{ role_code: string; user_count: number }>(
      `/adm/roles/${encodeURIComponent(roleCode)}/users`,
      {
        method: "PUT",
        body: JSON.stringify({ user_ids: userIds }),
      },
    );
  },

  async listUsers(
    page = 1,
    size = 20,
    search?: string,
    status?: string,
  ): Promise<AdminUserListResponse> {
    const params = new URLSearchParams({ page: String(page), size: String(size) });
    if (search && search.trim()) {
      params.append("search", search.trim());
    }
    if (status && status.trim()) {
      params.append("status", status.trim());
    }
    return apiFetch<AdminUserListResponse>(`/adm/users?${params.toString()}`, {
      method: "GET",
    });
  },

  async createUser(payload: {
    email: string;
    password: string;
    roles?: string[];
    status?: string;
  }): Promise<{ user: AdminUserItem }> {
    return apiFetch<{ user: AdminUserItem }>("/adm/users", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateUser(
    userId: string,
    payload: {
      status?: string;
      roles?: string[];
      password?: string;
    },
  ): Promise<{ user: AdminUserItem }> {
    return apiFetch<{ user: AdminUserItem }>(
      `/adm/users/${encodeURIComponent(userId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },
};

from __future__ import annotations

"""
企业管理后台请求与响应强类型契约模型 (Feature: Admin - Schemas)
统一收口 /adm/* 全部端点的 Input / Output Pydantic DTO：
- 全部 Request / Input 模型统一启用 ConfigDict(extra="forbid") 严防未定义脏字段注入；
- 全部 Response 模型仅保留前端与业务实际消费的精简字段，消除重复键与未使用审计冗余列。
"""

from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.schemas import PageData


# ==============================================================================
# 1. 硬件设备与通知管理 (/adm/devices/*)
# ==============================================================================
class BoundDeviceItem(BaseModel):
    device_id: str
    name: str = ""
    client_id: Optional[str] = None
    board_type: Optional[str] = None
    last_active_at: Optional[Any] = None
    last_ip: Optional[str] = None
    agent_id: Optional[str] = None
    agent_code: Optional[str] = None
    agent_name: Optional[str] = None
    is_active: bool = True
    is_online: Optional[bool] = None


class PendingDeviceItem(BaseModel):
    device_id: str
    bind_code: str
    client_id: Optional[str] = None
    board_type: Optional[str] = None
    last_ip: Optional[str] = None
    created_at: Optional[Any] = None
    is_online: bool = False


class DeviceListResponse(PageData[Union[PendingDeviceItem, BoundDeviceItem]]):
    require_bind: bool = True


class DeviceBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bind_code: Optional[str] = Field(default=None, description="设备播报的 6 位数字绑定码")
    device_id: Optional[str] = Field(default=None, description="直接指定设备 MAC / ID 绑定")
    client_id: Optional[str] = Field(
        default=None, description="客户端标识/白名单编码 (如 xiaoling-esp32, xiaoling-web)"
    )
    name: str = Field(default="", description="设备名称")
    agent_id: str = Field(..., min_length=1, description="绑定的智能体 UUID (必填)")
    is_active: Optional[bool] = Field(default=True, description="设备启用状态 (默认启用)")

    @model_validator(mode="after")
    def validate_target_identifier(self) -> "DeviceBindRequest":
        has_code = bool(self.bind_code and self.bind_code.strip())
        has_id = bool(self.device_id and self.device_id.strip())
        if not has_code and not has_id:
            raise ValueError("请提供 6 位 bind_code 或 device_id")
        return self


class DeviceBindResponse(BaseModel):
    device: BoundDeviceItem


class DeviceIdResponse(BaseModel):
    device_id: str


class DeviceReassignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_ids: List[str] = Field(..., description="目标设备 MAC / ID 列表")
    target_agent_id: str = Field(..., min_length=1, description="目标智能体 UUID")


class AgentTransferDevicesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_agent_id: str = Field(..., min_length=1, description="原智能体 UUID")
    target_agent_id: str = Field(..., min_length=1, description="目标智能体 UUID")


class DeviceBatchCountResponse(BaseModel):
    count: int = Field(..., description="受影响的设备数量")


class DeviceNotificationItem(BaseModel):
    id: str
    device_id: str
    category: str = "general"
    message: str
    status: str
    created_at: int
    device_name: Optional[str] = None
    device_client_id: Optional[str] = None


DeviceNotificationListResponse = PageData[DeviceNotificationItem]


class DeviceNotificationResendResponse(BaseModel):
    notification_id: str
    device_id: str
    status: str


# ==============================================================================
# 2. AI 智能体、模型服务商与 MCP 工具库治理 (/adm/ai/*)
# ==============================================================================
class AgentModelBindingItem(BaseModel):
    provider_id: str = Field(..., description="关联的模型提供商 UUID")
    name: str = Field(..., description="模型提供商实例名称")
    is_local: bool = Field(default=False, description="是否为本地私有部署模型")
    model_type_id: Optional[str] = Field(default=None, description="模型类型字典项 UUID")
    model_type: str = Field(..., description="模型类型标识 (vad/asr/llm/tts/s2s/vlm)")
    provider_brand_id: Optional[str] = Field(default=None, description="厂商字典项 UUID")
    brand_name: Optional[str] = Field(default=None, description="厂商名称 (本地模型固定为 Local)")
    api_protocol_id: Optional[str] = Field(default=None, description="兼容协议字典项 UUID")
    api_protocol: Optional[str] = Field(default=None, description="兼容协议标识 (如 OpenAI)")
    model_name: str = Field(default="", description="上游模型/资源名称")
    is_active: bool = Field(default=True, description="该模型提供商是否启用")
    is_default: bool = Field(default=False, description="是否为同模型类别下的默认首选模型")


class AgentModelBindingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(..., min_length=1, description="模型提供商 UUID")
    is_default: bool = Field(default=False, description="是否为同模型类别下的默认首选模型")


class AgentBoundToolItem(BaseModel):
    tool_id: str = Field(..., description="MCP 工具主键 UUID")
    name: str = Field(..., description="MCP 工具唯一名称")
    transport: str = Field(..., description="传输协议: streamable-http, sse, stdio")


class AgentModelsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    models: List[AgentModelBindingInput] = Field(
        default_factory=list,
        description="该智能体关联的全部模型配置列表 (全量同步至 ai_agent_models)",
    )


class AgentToolsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_ids: List[str] = Field(
        default_factory=list,
        description="该智能体关联的全部 MCP 工具 UUID 列表 (全量同步至 ai_agent_mcp)",
    )


class AgentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_code: str = Field(..., min_length=1, max_length=64, description="智能体唯一编码")
    name: str = Field(..., min_length=1, max_length=128, description="智能体名称")
    system_prompt: str = Field(default="", description="系统设定提示词")
    welcome_msg: str = Field(default="", description="开场欢迎语")
    is_active: bool = Field(default=True, description="是否启用智能体")


class AgentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_code: Optional[str] = Field(
        default=None, min_length=1, max_length=64, description="智能体唯一编码"
    )
    name: Optional[str] = Field(
        default=None, min_length=1, max_length=128, description="智能体名称"
    )
    system_prompt: Optional[str] = Field(default=None, description="系统设定提示词")
    welcome_msg: Optional[str] = Field(default=None, description="开场欢迎语")
    is_active: Optional[bool] = Field(default=None, description="是否启用智能体")


class AgentAdminItem(BaseModel):
    id: str = Field(..., description="智能体主键 UUID")
    agent_code: str = Field(..., description="智能体唯一编码")
    name: str = Field(..., description="智能体名称")
    system_prompt: str = Field(default="", description="系统提示词")
    welcome_msg: str = Field(default="", description="开场欢迎语")
    is_active: bool = Field(default=True, description="启用状态")
    models: List[AgentModelBindingItem] = Field(
        default_factory=list,
        description="已关联的模型提供商摘要明细列表",
    )
    tools: List[AgentBoundToolItem] = Field(
        default_factory=list,
        description="已关联的 MCP 工具摘要明细列表",
    )


AgentListResponse = PageData[AgentAdminItem]


class AgentSingleResponse(BaseModel):
    agent: AgentAdminItem


class AgentDeleteResponse(BaseModel):
    agent_id: str


class ProviderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="模型实例唯一名称 (本地模型对应 models/ 下子目录名)",
    )
    is_local: bool = Field(
        default=False, description="部署模式: False=云端模型, True=本地模型"
    )
    model_type_id: str = Field(
        ...,
        min_length=1,
        description="关联模型类型字典 UUID (sys_dictionaries: ai_model_type)",
    )
    provider_brand_id: Optional[str] = Field(
        default=None,
        description="关联厂商/品牌字典 UUID (sys_dictionaries: ai_provider_brand，云端必填)",
    )
    api_protocol_id: Optional[str] = Field(
        default=None,
        description="关联兼容接口协议字典 UUID (sys_dictionaries: ai_llm_protocol，云端 LLM/VLM 必传)",
    )
    model_name: Optional[str] = Field(
        default="",
        max_length=128,
        description="上游真实模型/音色标识 (云端必填，本地默认同 name)",
    )
    api_url: Optional[str] = Field(
        default="",
        max_length=512,
        description="主接口地址 (云端必填，本地无需填写)",
    )
    api_key: Optional[str] = Field(
        default="",
        description="主访问密钥 (云端必填，本地无需填写)",
    )
    config_payload: Optional[Dict[str, Any]] = Field(
        default_factory=dict, description="模型扩展配置参数 (JSON)"
    )
    is_active: bool = Field(default=True, description="是否启用")


class ProviderUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(
        default=None, min_length=1, max_length=64, description="模型实例唯一名称"
    )
    is_local: Optional[bool] = Field(
        default=None, description="部署模式: False=云端模型, True=本地模型"
    )
    model_type_id: Optional[str] = Field(
        default=None, description="关联模型类型字典 UUID (ai_model_type)"
    )
    provider_brand_id: Optional[str] = Field(
        default=None, description="关联厂商/品牌字典 UUID (ai_provider_brand)"
    )
    api_protocol_id: Optional[str] = Field(
        default=None, description="关联兼容接口协议字典 UUID (ai_llm_protocol)"
    )
    model_name: Optional[str] = Field(
        default=None, max_length=128, description="上游真实模型/音色标识"
    )
    api_url: Optional[str] = Field(
        default=None, max_length=512, description="主接口地址"
    )
    api_key: Optional[str] = Field(
        default=None, description="主访问密钥 (留空或传 '***' 表示不修改)"
    )
    config_payload: Optional[Dict[str, Any]] = Field(
        default=None, description="模型扩展配置参数 (JSON)"
    )
    is_active: Optional[bool] = Field(default=None, description="是否启用")


class ProviderBoundAgentItem(BaseModel):
    agent_id: str = Field(..., description="关联的智能体 UUID")
    agent_code: str = Field(..., description="智能体唯一编码")
    name: str = Field(..., description="智能体名称")
    is_active: bool = Field(default=True, description="智能体是否启用")


class ProviderAgentsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_ids: List[str] = Field(
        default_factory=list,
        description="该模型关联的全部智能体 UUID 列表 (全量同步至 ai_agent_models)",
    )


class ProviderAdminItem(BaseModel):
    id: str
    name: str
    model_type_id: str
    model_type: str
    provider_brand_id: Optional[str] = None
    brand_name: Optional[str] = None
    api_protocol_id: Optional[str] = None
    api_protocol: Optional[str] = None
    model_name: str = ""
    is_local: bool = False
    api_url: str = ""
    api_key: str = ""
    config_payload: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    agents: List[ProviderBoundAgentItem] = Field(default_factory=list)


ProviderListResponse = PageData[ProviderAdminItem]


class ProviderSingleResponse(BaseModel):
    provider: ProviderAdminItem


class ProviderDeleteResponse(BaseModel):
    provider_id: str


class ProviderTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: Optional[str] = Field(
        default=None, description="编辑已有模型时传入其 ID，若 api_key 留空则复用数据库原密钥"
    )
    is_local: bool = Field(default=False, description="是否为本地模型")
    name: Optional[str] = Field(default=None, description="本地模型名称")
    model_type_id: str = Field(..., min_length=1, description="模型类别字典 UUID")
    provider_brand_id: Optional[str] = Field(default=None, description="厂商字典 UUID")
    api_protocol_id: Optional[str] = Field(
        default=None, description="兼容协议字典 UUID (云端 LLM/VLM 必传)"
    )
    model_name: Optional[str] = Field(default=None, max_length=128, description="模型标识")
    api_url: Optional[str] = Field(default=None, max_length=512, description="接口地址")
    api_key: Optional[str] = Field(default=None, description="API Key")
    config_payload: Optional[Dict[str, Any]] = Field(
        default_factory=dict, description="可选扩展配置 (JSON)"
    )


class ProviderTestResponse(BaseModel):
    ok: bool
    latency_ms: int
    detail: str


class McpToolCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ..., min_length=1, max_length=64, description="MCP 工具实例唯一名称"
    )
    transport: str = Field(
        default="streamable-http",
        max_length=32,
        description="MCP 传输协议: streamable-http, sse, stdio",
    )
    endpoint_url: Optional[str] = Field(
        default="",
        max_length=512,
        description="远程 MCP 端点地址 (streamable-http / sse 必填)",
    )
    auth_token: Optional[str] = Field(
        default="",
        description="Bearer 鉴权密钥 (可选，保存后脱敏掩码)",
    )
    config_payload: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="MCP 扩展参数 (JSON: headers / timeout / command / args / env)",
    )
    is_active: bool = Field(default=True, description="是否启用")


class McpToolUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(
        default=None, min_length=1, max_length=64, description="MCP 工具实例唯一名称"
    )
    transport: Optional[str] = Field(
        default=None, max_length=32, description="MCP 传输协议: streamable-http, sse, stdio"
    )
    endpoint_url: Optional[str] = Field(
        default=None, max_length=512, description="远程 MCP 端点地址"
    )
    auth_token: Optional[str] = Field(
        default=None,
        description="Bearer 鉴权密钥 (传 '***' 表示保持原密钥不变，传空串 '' 表示清空鉴权)",
    )
    config_payload: Optional[Dict[str, Any]] = Field(
        default=None, description="MCP 扩展参数 (JSON)"
    )
    is_active: Optional[bool] = Field(default=None, description="是否启用")


class McpToolAgentsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_ids: List[str] = Field(
        default_factory=list,
        description="该 MCP 工具关联的全部智能体 UUID 列表 (全量同步至 ai_agent_mcp)",
    )


class McpToolAdminItem(BaseModel):
    id: str
    name: str
    transport: str
    endpoint_url: str = ""
    auth_token: str = ""
    config_payload: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    agents: List[ProviderBoundAgentItem] = Field(default_factory=list)


McpToolListResponse = PageData[McpToolAdminItem]


class McpToolSingleResponse(BaseModel):
    tool: McpToolAdminItem


class McpToolDeleteResponse(BaseModel):
    tool_id: str


class McpToolTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_id: Optional[str] = Field(
        default=None, description="编辑已有 MCP 工具时传入其 ID，若 auth_token 为 '***' 则复用数据库原密钥"
    )
    transport: str = Field(
        default="streamable-http",
        max_length=32,
        description="MCP 传输协议: streamable-http, sse, stdio",
    )
    endpoint_url: Optional[str] = Field(
        default="", max_length=512, description="远程 MCP 端点地址"
    )
    auth_token: Optional[str] = Field(
        default="", description="Bearer 鉴权密钥"
    )
    config_payload: Optional[Dict[str, Any]] = Field(
        default_factory=dict, description="MCP 扩展参数 (JSON)"
    )


McpToolTestResponse = ProviderTestResponse


# ==============================================================================
# 3. 系统动态配置治理 (/adm/settings*)
# ==============================================================================
class SettingCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=1, description="配置键")
    value: Any = Field(..., description="JSON 配置值")
    description: Optional[str] = Field(default="", description="配置用途说明")
    is_active: bool = Field(default=True, description="是否启用 (True/False)")


class SettingUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_key: Optional[str] = Field(default=None, description="修改后的配置键 (支持重命名)")
    value: Optional[Any] = Field(default=None, description="JSON 配置值 (不传则保持原值)")
    description: Optional[str] = Field(default=None, description="配置用途说明")
    is_active: Optional[bool] = Field(
        default=None, description="是否启用 (True/False，不传则保持原值)"
    )


class SettingItem(BaseModel):
    key: str
    value: Any
    description: str = ""
    is_active: bool = True
    updated_at: Optional[Any] = None


SettingListResponse = PageData[SettingItem]


class SettingSingleResponse(BaseModel):
    setting: SettingItem


class SettingDeleteResponse(BaseModel):
    deleted_key: str


# ==============================================================================
# 4. Casbin RBAC 角色与用户治理 (/adm/endpoints, /adm/roles*, /adm/users*)
# ==============================================================================
class EndpointItem(BaseModel):
    id: str
    endpoint: str
    action: str
    summary: str = ""
    description: str = ""


EndpointListResponse = PageData[EndpointItem]


class RolePermissionItem(BaseModel):
    id: str = ""
    resource: str
    action: str
    summary: str = ""


class RoleItem(BaseModel):
    role_code: str
    role_name: str
    description: str = ""
    is_system: bool = False
    permissions: List[RolePermissionItem] = Field(default_factory=list)
    user_count: int = 0
    updated_at: Optional[Any] = None


RoleListResponse = PageData[RoleItem]


class RoleNameItem(BaseModel):
    role_code: str
    role_name: str
    is_system: bool = False


class RoleNamesResponse(BaseModel):
    roles: List[RoleNameItem]


class RoleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: str = Field(..., description="角色唯一英文编码 (如 auditor, manager)")
    role_name: str = Field(..., description="角色中文名称 (如 审计员, 业务经理)")
    description: str = Field(default="", description="角色业务用途描述")
    endpoint_ids: List[str] = Field(default_factory=list, description="绑定的 API 端点 UUID 列表")


class RoleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_name: Optional[str] = Field(default=None, description="角色中文名称")
    description: Optional[str] = Field(default=None, description="角色业务描述")
    endpoint_ids: Optional[List[str]] = Field(
        default=None, description="修改后的 API 端点 UUID 列表"
    )


class RoleCreateResponse(BaseModel):
    role_code: str
    role_name: str


class RoleUpdateResponse(BaseModel):
    role_code: str


class RoleDeleteResponse(BaseModel):
    deleted_role: str


class RoleAssignedUserItem(BaseModel):
    id: str
    email: str = ""
    status: str = "active"


class RoleUsersResponse(BaseModel):
    role_code: str
    assigned_user_ids: List[str] = Field(default_factory=list)
    users: List[RoleAssignedUserItem] = Field(default_factory=list)


class RoleUsersUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_ids: List[str] = Field(default_factory=list, description="保存后该角色关联的全部用户 ID 列表")


class RoleUsersUpdateResponse(BaseModel):
    role_code: str
    user_count: int


class AdminUserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., description="用户邮箱")
    password: str = Field(..., min_length=6, description="初始登录密码")
    roles: List[str] = Field(default_factory=lambda: ["user"], description="初始角色编码列表")
    status: str = Field(default="active", description="账号状态 (active/disabled)")


class AdminUserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = Field(default=None, description="账号状态 (active/disabled)")
    roles: Optional[List[str]] = Field(default=None, description="修改赋予的角色编码列表")
    password: Optional[str] = Field(default=None, description="重设密码 (留空则不修改)")


class AdminUserItem(BaseModel):
    id: str
    email: str
    status: str = "active"
    roles: List[str] = Field(default_factory=list)
    created_at: Optional[Any] = None
    last_login_at: Optional[Any] = None


AdminUserListResponse = PageData[AdminUserItem]


class AdminUserSingleResponse(BaseModel):
    user: AdminUserItem


# ==============================================================================
# 5. 通用极简数据字典治理 (/adm/dict/*)
# ==============================================================================
class DictItemCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dict_type: str = Field(
        ..., min_length=1, max_length=64, description="字典分类编码 (如: ai_provider_brand)"
    )
    item_code: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="字典项唯一标识与展示名称 (如: OpenAI, DeepSeek)",
    )
    is_active: bool = Field(default=True, description="是否启用")


class DictItemUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_code: Optional[str] = Field(
        default=None, min_length=1, max_length=64, description="字典项标识与展示名称"
    )
    is_active: Optional[bool] = Field(default=None, description="是否启用")


class DictItem(BaseModel):
    id: str
    dict_type: str
    item_code: str
    is_active: bool = True
    created_at: Optional[Any] = None
    updated_at: Optional[Any] = None


DictItemListResponse = PageData[DictItem]


class DictItemSingleResponse(BaseModel):
    item: DictItem


class DictItemDeleteResponse(BaseModel):
    item_id: str

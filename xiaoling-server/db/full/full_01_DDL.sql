-- ============================================================================
-- full_01_DDL.sql: XiaoLing 智能硬件平台全量数据库 Schema、表结构与索引定义
-- 适用范围：独立 Schema (xiaoling) 全新初始化基线
--
-- 包含模块 (4 大正交领域 · 共 20 张核心业务表)：
--   1. usr_ : 管理端身份与认证域 (管理账户、双 Token 刷新凭据、认证安全审计) (3 张表)
--   2. sys_ : 系统管理与 RBAC 权限域 (动态配置、角色、受控端点、Casbin 策略、字典、验证码) (6 张表)
--   3. ai_  : 全模态 AI 与语音对话域 (提供商、智能体、模型映射、MCP 工具与映射、会话与消息、首音 Trace) (8 张表)
--   4. dev_ : 智能硬件物联网域 (硬件资产与配对码、OTA 固件管理、MQTT 主动通知) (3 张表)
-- ============================================================================

-- 0. 创建独立专属业务 Schema (零第三方扩展依赖，兼容标准 PostgreSQL 15+)
CREATE SCHEMA IF NOT EXISTS xiaoling;

SET search_path TO xiaoling, public;

-- 0.1 RFC 9562 标准时间有序 UUIDv7 纯内置 SQL 生成函数 (零第三方扩展依赖)
CREATE OR REPLACE FUNCTION xiaoling.uuid_generate_v7(p_ts TIMESTAMPTZ DEFAULT clock_timestamp())
RETURNS UUID
LANGUAGE sql
VOLATILE PARALLEL SAFE
AS $$
  SELECT encode(
    set_byte(
      set_byte(
        overlay(
          b PLACING substring(int8send(floor(extract(epoch FROM p_ts) * 1000)::bigint) FROM 3 FOR 6)
          FROM 1 FOR 6
        ),
        6, (get_byte(b, 6) & 15) | 112   -- version = 0b0111 (UUIDv7)
      ),
      8, (get_byte(b, 8) & 63) | 128     -- variant = 0b10 (RFC 9562)
    ),
    'hex'
  )::uuid
  FROM (SELECT uuid_send(gen_random_uuid()) AS b) s;
$$;

COMMENT ON FUNCTION xiaoling.uuid_generate_v7(TIMESTAMPTZ) IS
'RFC 9562 UUIDv7 生成器：前 48 位毫秒级 Unix 时间戳 + 4 位版本号(7) + 12 位随机数 + 2 位变体 + 62 位密码学随机数';

-- ============================================================================
-- 1. 管理端用户与认证域 (usr_)
-- ============================================================================

CREATE TABLE IF NOT EXISTS usr_users (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    email VARCHAR(128) NOT NULL,
    password_hash VARCHAR(256),
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_usr_users_email ON usr_users(email);
CREATE INDEX IF NOT EXISTS idx_usr_users_status ON usr_users(status);

CREATE TABLE IF NOT EXISTS usr_tokens (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    user_id UUID NOT NULL REFERENCES usr_users(id) ON DELETE CASCADE,
    refresh_token_hash VARCHAR(64) UNIQUE NOT NULL,
    client_platform VARCHAR(32),
    device_info VARCHAR(128),
    ip_address VARCHAR(45),
    is_revoked BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_usr_tokens_uid_revoked ON usr_tokens(user_id, is_revoked);
CREATE INDEX IF NOT EXISTS idx_usr_tokens_expires ON usr_tokens(expires_at);

CREATE TABLE IF NOT EXISTS usr_auth_logs (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    user_id UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    email VARCHAR(128),
    action VARCHAR(32) NOT NULL,
    provider VARCHAR(32),
    client_platform VARCHAR(32),
    ip_address VARCHAR(45),
    user_agent VARCHAR(512),
    status VARCHAR(16) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_usr_auth_logs_user_created ON usr_auth_logs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usr_auth_logs_email ON usr_auth_logs(email, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usr_auth_logs_action ON usr_auth_logs(action);

-- ============================================================================
-- 2. 系统管理与 RBAC 权限域 (sys_)
-- ============================================================================

CREATE TABLE IF NOT EXISTS sys_settings (
    key VARCHAR(64) PRIMARY KEY,
    value JSONB NOT NULL,
    description VARCHAR(256),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS sys_roles (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    role_code VARCHAR(64) UNIQUE NOT NULL,
    role_name VARCHAR(64) NOT NULL,
    description VARCHAR(255) DEFAULT '',
    is_system BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS sys_api_endpoints (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    endpoint VARCHAR(100) NOT NULL,
    action VARCHAR(10) NOT NULL,
    summary VARCHAR(50) NOT NULL,
    description VARCHAR(255) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_sys_api_endpoints UNIQUE (endpoint, action)
);

CREATE TABLE IF NOT EXISTS sys_casbin_rules (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    ptype VARCHAR(255) NOT NULL,
    v0 VARCHAR(255),
    v1 VARCHAR(255),
    v2 VARCHAR(255),
    v3 VARCHAR(255),
    v4 VARCHAR(255),
    v5 VARCHAR(255)
);

CREATE INDEX IF NOT EXISTS idx_casbin_rule_v0 ON sys_casbin_rules(v0);
CREATE INDEX IF NOT EXISTS idx_casbin_rule_v1 ON sys_casbin_rules(v1);
CREATE INDEX IF NOT EXISTS idx_casbin_rule_v2 ON sys_casbin_rules(v2);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sys_casbin_rules_tuple
    ON sys_casbin_rules (
        ptype,
        COALESCE(v0, ''),
        COALESCE(v1, ''),
        COALESCE(v2, ''),
        COALESCE(v3, ''),
        COALESCE(v4, ''),
        COALESCE(v5, '')
    );

CREATE TABLE IF NOT EXISTS sys_dictionaries (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    dict_type VARCHAR(64) NOT NULL,
    item_code VARCHAR(64) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    CONSTRAINT uk_sys_dict_type_code UNIQUE (dict_type, item_code)
);

CREATE INDEX IF NOT EXISTS idx_sys_dict_type_active
    ON sys_dictionaries(dict_type, is_active, item_code ASC);

CREATE TABLE IF NOT EXISTS sys_verify_codes (
    email VARCHAR(255) PRIMARY KEY,
    code VARCHAR(32) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    fail_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_verify_codes_expires_at ON sys_verify_codes(expires_at);

-- ============================================================================
-- 3. AI 核心域 (ai_)
-- ============================================================================

CREATE TABLE IF NOT EXISTS ai_model_providers (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    name VARCHAR(64) NOT NULL,
    model_type_id UUID NOT NULL REFERENCES sys_dictionaries(id) ON DELETE RESTRICT,
    provider_brand_id UUID REFERENCES sys_dictionaries(id) ON DELETE SET NULL,
    api_protocol_id UUID REFERENCES sys_dictionaries(id) ON DELETE RESTRICT,
    model_name VARCHAR(128),
    is_local BOOLEAN NOT NULL DEFAULT FALSE,
    api_url VARCHAR(512) NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    config_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    CONSTRAINT uq_ai_model_providers_name UNIQUE (name)
);

CREATE INDEX IF NOT EXISTS idx_ai_model_providers_type_id ON ai_model_providers(model_type_id, is_active);
CREATE INDEX IF NOT EXISTS idx_ai_providers_local ON ai_model_providers(is_local);
CREATE INDEX IF NOT EXISTS idx_ai_model_providers_brand_id ON ai_model_providers(provider_brand_id);
CREATE INDEX IF NOT EXISTS idx_ai_model_providers_protocol_id ON ai_model_providers(api_protocol_id);

CREATE TABLE IF NOT EXISTS ai_agents (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    agent_code VARCHAR(64) UNIQUE NOT NULL,
    name VARCHAR(64) NOT NULL,
    system_prompt TEXT,
    interaction_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ai_agent_models (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    agent_id UUID NOT NULL REFERENCES ai_agents(id) ON DELETE CASCADE,
    provider_id UUID NOT NULL REFERENCES ai_model_providers(id) ON DELETE RESTRICT,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    CONSTRAINT uq_ai_agent_models UNIQUE (agent_id, provider_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_agent_models_provider ON ai_agent_models(provider_id);

CREATE TABLE IF NOT EXISTS ai_mcp (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    name VARCHAR(64) NOT NULL,
    transport VARCHAR(32) NOT NULL,
    endpoint_url VARCHAR(512) NOT NULL DEFAULT '',
    auth_token TEXT NOT NULL DEFAULT '',
    config_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    CONSTRAINT uq_ai_mcp_name UNIQUE (name)
);

CREATE INDEX IF NOT EXISTS idx_ai_mcp_active ON ai_mcp(is_active, name ASC);

CREATE TABLE IF NOT EXISTS ai_agent_mcp (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    agent_id UUID NOT NULL REFERENCES ai_agents(id) ON DELETE CASCADE,
    mcp_id UUID NOT NULL REFERENCES ai_mcp(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    CONSTRAINT uq_ai_agent_mcp UNIQUE (agent_id, mcp_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_agent_mcp_mcp ON ai_agent_mcp(mcp_id);

-- ============================================================================
-- 4. 智能硬件设备域 (dev_)
-- ============================================================================

CREATE TABLE IF NOT EXISTS dev_devices (
    device_id VARCHAR(64) PRIMARY KEY,
    client_id VARCHAR(64),
    board_type VARCHAR(64) DEFAULT 'Unknown',
    name VARCHAR(128) DEFAULT '',
    agent_id UUID REFERENCES ai_agents(id) ON DELETE SET NULL,
    is_bound BOOLEAN DEFAULT FALSE,
    bind_code VARCHAR(16),
    bound_at TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_ip VARCHAR(45),
    last_active_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_dev_devices_agent ON dev_devices(agent_id);
CREATE INDEX IF NOT EXISTS idx_dev_devices_bind_code ON dev_devices(bind_code) WHERE is_bound = FALSE;
CREATE INDEX IF NOT EXISTS idx_dev_devices_bound_sort
    ON dev_devices(bound_at DESC NULLS LAST, device_id ASC) WHERE is_bound = TRUE;
CREATE INDEX IF NOT EXISTS idx_dev_devices_pending_sort
    ON dev_devices(updated_at DESC NULLS LAST, device_id ASC)
    WHERE is_bound = FALSE AND is_active = TRUE AND bind_code IS NOT NULL;

CREATE TABLE IF NOT EXISTS dev_firmwares (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    board_type VARCHAR(64) NOT NULL,
    version VARCHAR(32) NOT NULL,
    file_name VARCHAR(128) NOT NULL,
    file_path VARCHAR(256) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    file_hash VARCHAR(64) NOT NULL,
    is_published BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by UUID REFERENCES usr_users(id) ON DELETE SET NULL,
    UNIQUE(board_type, version)
);

CREATE INDEX IF NOT EXISTS idx_dev_firmwares_board_pub
    ON dev_firmwares(board_type, is_published, created_at DESC);

CREATE TABLE IF NOT EXISTS dev_notifications (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    device_id VARCHAR(64) NOT NULL REFERENCES dev_devices(device_id) ON DELETE CASCADE,
    category VARCHAR(32) NOT NULL DEFAULT 'general',
    message TEXT NOT NULL,
    audio_file VARCHAR(256),
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dev_notifications_dev_time ON dev_notifications(device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_dev_notifications_status ON dev_notifications(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_dev_notifications_created ON dev_notifications(created_at DESC, id DESC);

-- ============================================================================
-- 5. 语音交互对话会话与首音延迟追踪域 (ai_ 扩展)
-- ============================================================================

CREATE TABLE IF NOT EXISTS ai_chat_sessions (
    session_id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    device_id VARCHAR(64) NOT NULL REFERENCES dev_devices(device_id) ON DELETE CASCADE,
    title VARCHAR(128),
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    agent_id UUID REFERENCES ai_agents(id) ON DELETE SET NULL,
    ended_at TIMESTAMPTZ,
    close_reason VARCHAR(64),
    last_message_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_chat_sessions_device ON ai_chat_sessions(device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_chat_sessions_agent_status
    ON ai_chat_sessions(agent_id, status) WHERE agent_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ai_chat_messages (
    id UUID PRIMARY KEY DEFAULT xiaoling.uuid_generate_v7(),
    session_id UUID NOT NULL REFERENCES ai_chat_sessions(session_id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    content TEXT,
    input_tokens INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    model_provider_id UUID REFERENCES ai_model_providers(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_chat_msg_session ON ai_chat_messages(session_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_ai_chat_msg_provider ON ai_chat_messages(model_provider_id) WHERE model_provider_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ai_traces (
    trace_id VARCHAR(64) PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES ai_chat_sessions(session_id) ON DELETE CASCADE,
    message_id UUID REFERENCES ai_chat_messages(id) ON DELETE SET NULL,
    vad_latency_ms INT,
    asr_latency_ms INT,
    llm_first_token_latency_ms INT,
    tts_first_chunk_latency_ms INT,
    total_latency_ms INT,
    status VARCHAR(16) NOT NULL DEFAULT 'completed',
    tool_calls JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_traces_session ON ai_traces(session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_traces_status ON ai_traces(status, created_at DESC) WHERE status != 'completed';
CREATE INDEX IF NOT EXISTS idx_ai_traces_message ON ai_traces(message_id) WHERE message_id IS NOT NULL;

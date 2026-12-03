-- ============================================================================
-- full_02_Seed_local.sql: XiaoLing 开源版全量初始化种子数据 (Schema: xiaoling)
-- 仅包含智能硬件、全模态语音模型占位、小灵默认智能体与管理端 RBAC，零明文密钥
-- ============================================================================

SET search_path TO xiaoling, public;

TRUNCATE TABLE
    usr_auth_logs,
    usr_tokens,
    usr_users,
    sys_dictionaries,
    sys_casbin_rules,
    sys_api_endpoints,
    sys_roles,
    sys_settings,
    sys_verify_codes,
    dev_notifications,
    dev_firmwares,
    dev_devices,
    ai_traces,
    ai_chat_messages,
    ai_chat_sessions,
    ai_agent_mcp,
    ai_mcp,
    ai_agent_models,
    ai_agents,
    ai_model_providers
CASCADE;

-- 0. 数据字典初始化
INSERT INTO sys_dictionaries (id, dict_type, item_code, is_active)
VALUES
    ('01930000-0000-7000-8000-000000010001', 'ai_provider_brand', 'OpenAI', TRUE),
    ('01930000-0000-7000-8000-000000010002', 'ai_provider_brand', 'DeepSeek', TRUE),
    ('01930000-0000-7000-8000-000000010003', 'ai_provider_brand', 'Aliyun', TRUE),
    ('01930000-0000-7000-8000-000000010004', 'ai_provider_brand', 'Volcengine', TRUE),
    ('01930000-0000-7000-8000-000000010005', 'ai_provider_brand', 'Azure', TRUE),
    ('01930000-0000-7000-8000-000000010006', 'ai_provider_brand', 'MiniMax', TRUE),
    ('01930000-0000-7000-8000-000000010007', 'ai_provider_brand', 'Zhipu', TRUE),
    ('01930000-0000-7000-8000-000000010008', 'ai_provider_brand', 'Baidu', TRUE),
    ('01930000-0000-7000-8000-000000010009', 'ai_provider_brand', 'Tencent', TRUE),
    ('01930000-0000-7000-8000-000000010010', 'ai_provider_brand', 'Local', TRUE),
    ('01930000-0000-7000-8000-000000010011', 'ai_model_type', 'asr', TRUE),
    ('01930000-0000-7000-8000-000000010013', 'ai_model_type', 'llm', TRUE),
    ('01930000-0000-7000-8000-000000010014', 'ai_model_type', 's2s', TRUE),
    ('01930000-0000-7000-8000-000000010015', 'ai_model_type', 'tts', TRUE),
    ('01930000-0000-7000-8000-000000010016', 'ai_model_type', 'vad', TRUE),
    ('01930000-0000-7000-8000-000000010017', 'ai_model_type', 'vlm', TRUE),
    ('01930000-0000-7000-8000-000000010018', 'device_client_id', 'Public', TRUE),
    ('01930000-0000-7000-8000-000000010019', 'device_client_id', 'xiaoling-esp32', TRUE),
    ('01930000-0000-7000-8000-000000010020', 'device_client_id', 'xiaoling-web', TRUE),
    ('01930000-0000-7000-8000-000000010021', 'ai_llm_protocol', 'OpenAI', TRUE)
ON CONFLICT (dict_type, item_code) DO NOTHING;

-- 1. 硬件语音模型提供商示例 (云端 API Key 统一为空，请在管理后台配置真实凭证后使用)
INSERT INTO ai_model_providers (
    id, name, model_type_id, provider_brand_id, api_protocol_id,
    model_name, is_local, api_url, api_key, config_payload, is_active
)
VALUES
    (
        '01930000-0000-7000-8000-000000020001',
        'snakers4_silero-vad',
        '01930000-0000-7000-8000-000000010016',
        '01930000-0000-7000-8000-000000010010',
        NULL,
        'snakers4_silero-vad',
        TRUE, '', '',
        '{"threshold": 0.5, "threshold_low": 0.2, "min_silence_duration_ms": 500}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020002',
        'SenseVoiceSmall',
        '01930000-0000-7000-8000-000000010011',
        '01930000-0000-7000-8000-000000010010',
        NULL,
        'SenseVoiceSmall',
        TRUE, '', '',
        '{"language": "auto"}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020003',
        'OpenAI-GPT-4o-mini',
        '01930000-0000-7000-8000-000000010013',
        '01930000-0000-7000-8000-000000010001',
        '01930000-0000-7000-8000-000000010021',
        'gpt-4o-mini',
        FALSE, 'https://api.openai.com/v1', '',
        '{"temperature": 0.7, "max_completion_tokens": 500}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020004',
        'DeepSeek-Chat',
        '01930000-0000-7000-8000-000000010013',
        '01930000-0000-7000-8000-000000010002',
        '01930000-0000-7000-8000-000000010021',
        'deepseek-chat',
        FALSE, 'https://api.deepseek.com', '',
        '{"temperature": 0.7, "max_tokens": 500}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020005',
        'MeloTTS-Chinese',
        '01930000-0000-7000-8000-000000010015',
        '01930000-0000-7000-8000-000000010010',
        NULL,
        'MeloTTS-Chinese',
        TRUE, '', '',
        '{"device": "cpu", "language": "ZH", "speaker": "ZH", "speed": 1.0, "gain_db": 15.0, "format": "pcm", "output_format": "raw-16khz-16bit-mono-pcm"}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020006',
        'Azure-TTS-Xiaoxiao',
        '01930000-0000-7000-8000-000000010015',
        '01930000-0000-7000-8000-000000010005',
        NULL,
        'zh-CN-XiaoxiaoNeural',
        FALSE, 'https://eastasia.tts.speech.microsoft.com/cognitiveservices/v1', '',
        '{"region": "eastasia", "voice": "zh-CN-XiaoxiaoNeural", "volume": 50, "rate": 0, "pitch": 0, "output_format": "raw-16khz-16bit-mono-pcm"}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020007',
        'OpenAI-Realtime',
        '01930000-0000-7000-8000-000000010014',
        '01930000-0000-7000-8000-000000010001',
        NULL,
        'gpt-4o-realtime-preview',
        FALSE, 'wss://api.openai.com/v1/realtime?model=gpt-4o-realtime-preview', '',
        '{"voice": "alloy", "sample_rate": 24000}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000020010',
        'OpenAI-Vision-VLM',
        '01930000-0000-7000-8000-000000010017',
        '01930000-0000-7000-8000-000000010001',
        '01930000-0000-7000-8000-000000010021',
        'gpt-4o-mini',
        FALSE, 'https://api.openai.com/v1', '',
        '{"temperature": 0.5, "max_completion_tokens": 800}'::jsonb,
        TRUE
    );

-- 2. 默认智能体 (Cascade 级联流式管道与 S2S 端到端实时管道)
INSERT INTO ai_agents (id, agent_code, name, system_prompt, interaction_config, is_active)
VALUES
    (
        '01930000-0000-7000-8000-000000030001',
        'default-local',
        '小灵-全功能语音助理',
        '你是AI智能硬件语音助理小灵。请使用口语化表达，句子简短，单次发言控制在 1 到 3 句话以内。',
        '{"welcome_msg": "在呢，请随时吩咐我", "ending_msg": "再见啦，有需要随时叫我哦", "wakeup_words": ["你好小智"], "exit_commands": ["退出", "关闭", "退下", "再见", "拜拜", "goodbye", "bye"]}'::jsonb,
        TRUE
    ),
    (
        '01930000-0000-7000-8000-000000030002',
        'realtime-s2s',
        '实时极速端到端助理 (S2S)',
        'You are a helpful and concise voice assistant. Always answer directly in natural conversational speech.',
        '{"welcome_msg": "Hello! I am ready to talk with you in real-time.", "ending_msg": "Goodbye! Feel free to talk to me anytime.", "wakeup_words": ["hello", "hi"], "exit_commands": ["退出", "close", "bye"]}'::jsonb,
        TRUE
    );

-- 3. 智能体与模型提供商绑定
INSERT INTO ai_agent_models (agent_id, provider_id, is_default)
VALUES
    ('01930000-0000-7000-8000-000000030001', '01930000-0000-7000-8000-000000020001', TRUE),
    ('01930000-0000-7000-8000-000000030001', '01930000-0000-7000-8000-000000020002', TRUE),
    ('01930000-0000-7000-8000-000000030001', '01930000-0000-7000-8000-000000020003', TRUE),
    ('01930000-0000-7000-8000-000000030001', '01930000-0000-7000-8000-000000020005', TRUE),
    ('01930000-0000-7000-8000-000000030001', '01930000-0000-7000-8000-000000020010', TRUE),
    ('01930000-0000-7000-8000-000000030002', '01930000-0000-7000-8000-000000020007', TRUE)
ON CONFLICT (agent_id, provider_id) DO NOTHING;

-- 4. 本地开发示例设备关联
INSERT INTO dev_devices (device_id, client_id, board_type, name, agent_id, is_bound, bound_at, is_active)
VALUES
    ('11:22:33:44:55:66', 'xiaoling-esp32', 'esp32-s3-box-3', '本地示例测试设备', '01930000-0000-7000-8000-000000030001', TRUE, NOW(), TRUE)
ON CONFLICT (device_id) DO UPDATE SET
    is_bound = TRUE,
    agent_id = EXCLUDED.agent_id,
    name = EXCLUDED.name;

-- 5. 系统动态业务配置
INSERT INTO sys_settings (key, value, description, updated_at) VALUES
('auth.default_user_role', '"user"'::jsonb, '管理平台注册用户默认分配的 Casbin 权限角色', NOW()),
('auth.microsoft_default_role', '"admin"'::jsonb, 'Microsoft Entra ID 企业 SSO 单点登录默认分配角色', NOW()),
('device.default_agent_code', '"default-local"'::jsonb, '硬件设备首次接入及服务启动预热默认加载的智能体编码', NOW())
ON CONFLICT (key) DO UPDATE SET
    value = EXCLUDED.value,
    description = EXCLUDED.description,
    updated_at = NOW();

-- 6. 初始超级管理员示例账号 (默认邮箱: admin@example.com / 初始密码: 123456，首次登录后请立即修改！)
INSERT INTO usr_users (email, password_hash, status)
VALUES (
    'admin@example.com',
    '$2b$12$JeiV9QzGQHYyCBffn2qSF.1AClZp.S4YyBbQtG5w1lT9NZ8PB5odq',
    'active'
)
ON CONFLICT (email) DO NOTHING;

-- 7. 系统内置核心角色元数据
INSERT INTO sys_roles (role_code, role_name, description, is_system)
VALUES
    ('admin', '超级管理员', '拥有小灵智能硬件系统全部功能与数据的最高控制权限', TRUE),
    ('user', '普通成员', '拥有访问个人中心的基础权限', TRUE)
ON CONFLICT (role_code) DO UPDATE
SET role_name = EXCLUDED.role_name,
    description = EXCLUDED.description,
    is_system = EXCLUDED.is_system,
    updated_at = NOW();

-- 8. Casbin RBAC 初始策略规则
INSERT INTO sys_casbin_rules (ptype, v0, v1, v2)
SELECT 'p', 'admin', '/*', '*'
WHERE NOT EXISTS (SELECT 1 FROM sys_casbin_rules WHERE ptype = 'p' AND v0 = 'admin' AND v1 = '/*' AND v2 = '*');

INSERT INTO sys_casbin_rules (ptype, v0, v1, v2)
SELECT 'p', 'user', '/usr/*', '*'
WHERE NOT EXISTS (SELECT 1 FROM sys_casbin_rules WHERE ptype = 'p' AND v0 = 'user' AND v1 = '/usr/*' AND v2 = '*');

INSERT INTO sys_casbin_rules (ptype, v0, v1)
SELECT 'g', id::text, 'admin'
FROM usr_users
WHERE email = 'admin@example.com'
  AND NOT EXISTS (
      SELECT 1 FROM sys_casbin_rules exist_r
      WHERE exist_r.ptype = 'g' AND exist_r.v0 = usr_users.id::text AND exist_r.v1 = 'admin'
  );

# -*- coding: utf-8 -*-
"""
XiaoLing Server Feature-based 业务特性领域层
按智能硬件业务场景划分：
- device: 硬件设备全双工语音对话 (/dev/ws)、OTA 发现激活、多模态视觉 (/dev/vision) 与 MQTT 主动通知
- admin: 企业管理后台 (/adm/*)：设备雷达、AI 智能体与模型/MCP治理、系统参数字典及 Casbin RBAC 权限管理
- user: 管理端身份认证与个人中心 (/pbl/auth/*, /usr/*：邮箱密码与 Microsoft Entra ID 企业 SSO)
"""

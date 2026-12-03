"""
系统提示词管理器模块（精简版，已移除外部 context_providers、IP 归属地与天气查询）
"""

import os
from typing import Dict, Any
from config.logger import get_logger
from config.settings import get_project_dir
from jinja2.sandbox import SandboxedEnvironment

logger = get_logger(__name__)

# 使用受限沙箱环境渲染提示词模板，阻断 SSTI 任意对象属性访问与代码执行 (SEC-19)
_PROMPT_SANDBOX_ENV = SandboxedEnvironment(autoescape=False)


class PromptManager:
    """系统提示词管理器"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.base_prompt_template = None

        from core.utils.cache.manager import cache_manager, CacheType

        self.cache_manager = cache_manager
        self.CacheType = CacheType
        self._load_base_template()

    def _load_base_template(self):
        try:
            template_path = self.config.get("prompt_template") or "agent-base-prompt.txt"
            if not os.path.isabs(template_path):
                candidate = os.path.join(get_project_dir(), template_path)
                if os.path.exists(candidate):
                    template_path = candidate

            cache_key = f"prompt_template:{template_path}"
            cached_template = self.cache_manager.get(self.CacheType.CONFIG, cache_key)
            if cached_template is not None:
                self.base_prompt_template = cached_template
                return

            if os.path.exists(template_path):
                with open(template_path, "r", encoding="utf-8") as f:
                    template_content = f.read()
                self.cache_manager.set(self.CacheType.CONFIG, cache_key, template_content)
                self.base_prompt_template = template_content
        except Exception as e:
            logger.error(f"加载提示词模板失败: {e}")

    def get_quick_prompt(self, user_prompt: str, device_id: str = None) -> str:
        return user_prompt

    def _get_current_time_info(self) -> tuple:
        from .current_time import (
            get_current_date,
            get_current_weekday,
            get_current_lunar_date,
        )

        today_date = get_current_date()
        today_weekday = get_current_weekday()
        lunar_date = get_current_lunar_date() + "\n"
        return today_date, today_weekday, lunar_date

    def build_enhanced_prompt(
        self, user_prompt: str, device_id: str, client_ip: str = None, *args, **kwargs
    ) -> str:
        if not self.base_prompt_template:
            return user_prompt

        try:
            today_date, today_weekday, lunar_date = self._get_current_time_info()

            template = _PROMPT_SANDBOX_ENV.from_string(self.base_prompt_template)
            return template.render(
                base_prompt=user_prompt,
                current_time="{{current_time}}",
                today_date=today_date,
                today_weekday=today_weekday,
                lunar_date=lunar_date,
                device_id=device_id,
                client_ip=client_ip,
                dynamic_context="",
                language="中文",
                *args,
                **kwargs,
            )
        except Exception as e:
            logger.error(f"构建增强提示词失败: {e}")
            return user_prompt

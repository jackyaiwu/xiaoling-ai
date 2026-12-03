from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from config.logger import get_logger
from config.schema import VoiceAIConfig
from config.settings import load_typed_config
from core.ai.providers.factory import create_provider, validate_provider_spec
from core.ai.providers.spec import (
    PROTOCOL_REQUIRED_TYPES,
    SUPPORTED_MODEL_TYPES,
    ProviderSpec,
    validate_local_model_subdir,
)
from core.db.base import BaseRepository
from core.security.ssrf import validate_outbound_service_url_async
from core.utils.util import restore_masked_secrets

logger = get_logger(__name__)

_PROVIDER_URL_KEYS = ("url", "base_url", "api_url", "submit_url", "query_url")
_REDUNDANT_CLOUD_PAYLOAD_KEYS = (
    "model_name",
    "url",
    "base_url",
    "api_url",
    "api_key",
    "access_key",
    "subscription_key",
)
_SUPPORTED_MCP_TRANSPORTS = frozenset({"streamable-http", "sse", "stdio"})


def _contains_masked_marker(val: Any) -> bool:
    if val == "***":
        return True
    if isinstance(val, dict):
        return any(_contains_masked_marker(v) for v in val.values())
    if isinstance(val, list):
        return any(_contains_masked_marker(v) for v in val)
    return False


def _is_stdio_mcp_enabled() -> bool:
    if os.getenv("VOICEAI_ALLOW_STDIO_MCP", "0").strip() == "1":
        return True
    return bool(load_typed_config().server.allow_stdio_mcp)


def _normalize_mcp_transport(raw_transport: Optional[str]) -> str:
    clean = (raw_transport or "").strip().lower()
    if clean == "http":
        clean = "streamable-http"
    if clean not in _SUPPORTED_MCP_TRANSPORTS:
        raise ValueError(
            f"不支持的 MCP 传输协议 [{raw_transport}]，仅支持: streamable-http, sse, stdio"
        )
    return clean


def _sanitize_mcp_payload(
    transport: str,
    config_payload: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    payload = dict(BaseRepository.ensure_json_dict(config_payload))
    if transport in ("streamable-http", "sse"):
        payload.pop("url", None)
        payload.pop("transport", None)
        payload.pop("command", None)
        payload.pop("args", None)
        payload.pop("env", None)
    else:
        payload.pop("url", None)
        payload.pop("transport", None)
        payload.pop("headers", None)
    return payload


def _build_mcp_runtime_config(
    *,
    transport: str,
    endpoint_url: str,
    auth_token: str,
    config_payload: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """将 ai_mcp 结构化列合并组装为 ServerMCPClient 所需的运行时字典"""
    cfg = dict(BaseRepository.ensure_json_dict(config_payload))
    norm_transport = _normalize_mcp_transport(transport)
    if norm_transport == "stdio":
        cfg["transport"] = "stdio"
        return cfg

    cfg["url"] = (endpoint_url or "").strip()
    cfg["transport"] = norm_transport
    clean_token = (auth_token or "").strip()
    if clean_token:
        raw_headers = cfg.get("headers")
        headers = dict(raw_headers) if isinstance(raw_headers, dict) else {}
        if "Authorization" not in headers:
            headers["Authorization"] = (
                clean_token
                if clean_token.lower().startswith("bearer ")
                else f"Bearer {clean_token}"
            )
        cfg["headers"] = headers
    return cfg


async def _validate_single_outbound_url(raw_val: str) -> None:
    val_str = raw_val.strip()
    if not val_str:
        return
    if val_str.lower().startswith(("ws://", "wss://")):
        http_equiv = (
            "http://" + val_str[5:]
            if val_str.lower().startswith("ws://")
            else "https://" + val_str[6:]
        )
        await validate_outbound_service_url_async(http_equiv, strict_dns=False)
    else:
        await validate_outbound_service_url_async(val_str, strict_dns=False)


async def _validate_config_urls(
    config_payload: Optional[Dict[str, Any]],
    api_url: Optional[str] = None,
) -> None:
    """对模型服务商顶层 api_url、扩展配置或 MCP 工具中的出站 URL 执行防 SSRF 校验 (NEW-05)"""
    if isinstance(api_url, str) and api_url.strip():
        await _validate_single_outbound_url(api_url)
    if not isinstance(config_payload, dict):
        return
    for k in _PROVIDER_URL_KEYS:
        raw_val = config_payload.get(k)
        if isinstance(raw_val, str) and raw_val.strip():
            await _validate_single_outbound_url(raw_val)


def _sanitize_provider_payload(
    config_payload: Optional[Dict[str, Any]],
    *,
    strip_cloud_redundant: bool = False,
) -> Dict[str, Any]:
    """清理 config_payload 中与云端结构化顶层列重复的冗余键"""
    payload = dict(BaseRepository.ensure_json_dict(config_payload))
    if strip_cloud_redundant:
        for k in _REDUNDANT_CLOUD_PAYLOAD_KEYS:
            payload.pop(k, None)
    return payload


class AgentRepository(BaseRepository):
    """统一 AI 智能体与模型提供商仓储 (ai_agents, ai_model_providers, ai_agent_models, ai_mcp, ai_agent_mcp)"""

    @staticmethod
    def resolve_provider_config(
        *,
        name: str = "",
        model_type: str = "",
        is_local: bool = False,
        brand_name: Optional[str] = None,
        api_protocol: Optional[str] = None,
        config_payload: Optional[Dict[str, Any]] = None,
        system_config: Optional[VoiceAIConfig | Dict[str, Any]] = None,
        root_dir: Optional[str] = None,
        provider_id: Optional[str] = None,
        model_name: Optional[str] = None,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """将模型服务商属性与宿主机存储根目录解析为标准化的运行时字典（内置本地模型路径防逃逸校验）"""
        raw_dict: Dict[str, Any] = {
            "provider_id": provider_id,
            "name": name,
            "model_type": model_type or ("vad" if is_local else "llm"),
            "is_local": is_local,
            "brand_name": brand_name,
            "api_protocol": api_protocol,
            "model_name": model_name or name,
            "api_url": api_url or "",
            "api_key": api_key or "",
            "config_payload": BaseRepository.ensure_json_dict(config_payload),
        }
        spec = ProviderSpec.from_dict(
            raw_dict,
            system_config=system_config,
            root_dir=root_dir,
            validate_local_path=True,
        )
        return spec.to_dict()

    @staticmethod
    def _format_provider_row(raw: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": str(raw["id"]),
            "name": str(raw["name"]),
            "model_type_id": str(raw["model_type_id"]),
            "model_type": str(raw["model_type"]),
            "provider_brand_id": (
                str(raw["provider_brand_id"]) if raw.get("provider_brand_id") else None
            ),
            "brand_name": str(raw["brand_name"]) if raw.get("brand_name") else None,
            "api_protocol_id": (
                str(raw["api_protocol_id"]) if raw.get("api_protocol_id") else None
            ),
            "api_protocol": str(raw["api_protocol"]) if raw.get("api_protocol") else None,
            "model_name": str(raw.get("model_name") or ""),
            "is_local": bool(raw.get("is_local", False)),
            "api_url": str(raw.get("api_url") or ""),
            "api_key": str(raw.get("api_key") or ""),
            "config_payload": BaseRepository.ensure_json_dict(raw.get("config_payload")),
            "is_active": bool(raw.get("is_active", True)),
            "agents": list(raw.get("agents") or []),
        }

    @staticmethod
    def _format_mcp_tool_row(raw: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": str(raw["id"]),
            "name": str(raw["name"]),
            "transport": str(raw.get("transport") or "streamable-http"),
            "endpoint_url": str(raw.get("endpoint_url") or ""),
            "auth_token": str(raw.get("auth_token") or ""),
            "config_payload": BaseRepository.ensure_json_dict(raw.get("config_payload")),
            "is_active": bool(raw.get("is_active", True)),
            "agents": list(raw.get("agents") or []),
        }

    @staticmethod
    def _format_admin_agent_row(
        raw: Dict[str, Any],
        bound_models: Optional[List[Dict[str, Any]]] = None,
        bound_tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """格式化管理后台智能体视图：严格按契约输出 id, agent_code, name, system_prompt, welcome_msg, is_active, models, tools"""
        icfg = BaseRepository.ensure_json_dict(raw.get("interaction_config"))
        return {
            "id": str(raw["id"]),
            "agent_code": raw["agent_code"],
            "name": raw["name"],
            "system_prompt": raw.get("system_prompt") or "",
            "welcome_msg": str(icfg.get("welcome_msg") or ""),
            "is_active": bool(raw["is_active"]),
            "models": list(bound_models or []),
            "tools": list(bound_tools or []),
        }

    async def _resolve_dict_entry(
        self,
        conn: Any,
        dict_id: str,
        expected_dict_type: str,
        field_label: str,
    ) -> Tuple[uuid.UUID, str]:
        target_uuid = self.parse_required_uuid(dict_id, field_label)
        row = await conn.fetchrow(
            """
            SELECT id, item_code, is_active
            FROM sys_dictionaries
            WHERE id = $1 AND dict_type = $2
            """,
            target_uuid,
            expected_dict_type,
        )
        if not row:
            raise ValueError(
                f"无效的 {field_label}：在字典 [{expected_dict_type}] 中未找到 {dict_id}"
            )
        if not row["is_active"]:
            raise ValueError(f"字典项 [{row['item_code']}] 已停用，无法选用")
        return row["id"], str(row["item_code"])

    async def _resolve_model_type_entry(
        self,
        conn: Any,
        model_type_id: Optional[str] = None,
        model_type_code: Optional[str] = None,
    ) -> Tuple[uuid.UUID, str]:
        if model_type_id and str(model_type_id).strip():
            type_uuid, code = await self._resolve_dict_entry(
                conn, model_type_id, "ai_model_type", "model_type_id"
            )
            norm = code.strip().lower()
            if norm not in SUPPORTED_MODEL_TYPES:
                raise ValueError(
                    f"不支持的模型类型 [{code}]，仅支持: {', '.join(sorted(SUPPORTED_MODEL_TYPES))}"
                )
            return type_uuid, code

        clean_code = (model_type_code or "").strip().lower()
        if not clean_code:
            raise ValueError("必须指定模型类别 (model_type_id 或 model_type)")
        if clean_code not in SUPPORTED_MODEL_TYPES:
            raise ValueError(
                f"不支持的模型类型 [{clean_code}]，仅支持: {', '.join(sorted(SUPPORTED_MODEL_TYPES))}"
            )
        row = await conn.fetchrow(
            """
            SELECT id, item_code, is_active
            FROM sys_dictionaries
            WHERE dict_type = 'ai_model_type' AND LOWER(item_code) = $1
            """,
            clean_code,
        )
        if not row:
            raise ValueError(
                f"系统字典 [ai_model_type] 中尚未初始化模型类别 [{clean_code}]"
            )
        if not row["is_active"]:
            raise ValueError(f"模型类别字典项 [{row['item_code']}] 已停用")
        return row["id"], str(row["item_code"])

    async def _normalize_and_validate_model_bindings(
        self,
        conn: Any,
        raw_bindings: List[Dict[str, Any]],
    ) -> List[Tuple[uuid.UUID, bool]]:
        """校验智能体绑定的多模型列表：每个已选模型类别必须且只能有 1 个默认主模型（单模型自动设为默认）"""
        ordered_uuids: List[uuid.UUID] = []
        default_flags: Dict[uuid.UUID, bool] = {}

        for item in raw_bindings:
            pid_str = str(item.get("provider_id") or "").strip()
            if not pid_str:
                continue
            pu = self.parse_required_uuid(pid_str, "provider_id")
            is_def = bool(item.get("is_default", False))
            if pu not in default_flags:
                ordered_uuids.append(pu)
                default_flags[pu] = is_def
            elif is_def:
                default_flags[pu] = True

        if not ordered_uuids:
            return []

        rows = await conn.fetch(
            """
            SELECT
                p.id,
                p.name,
                p.is_active,
                dt.item_code AS model_type
            FROM ai_model_providers p
            JOIN sys_dictionaries dt ON p.model_type_id = dt.id
            WHERE p.id = ANY($1::uuid[])
            """,
            ordered_uuids,
        )
        found_map = {r["id"]: r for r in rows}
        missing = [str(u) for u in ordered_uuids if u not in found_map]
        if missing:
            raise ValueError(f"包含不存在的模型提供商 ID: {', '.join(missing)}")

        by_type: Dict[str, List[uuid.UUID]] = {}
        type_display: Dict[str, str] = {}
        for u in ordered_uuids:
            r = found_map[u]
            if not r["is_active"]:
                raise ValueError(f"模型 [{r['name']}] 已停用，无法绑定到智能体")
            raw_type = str(r["model_type"] or "")
            norm_type = raw_type.strip().lower()
            by_type.setdefault(norm_type, []).append(u)
            type_display.setdefault(norm_type, raw_type)

        for norm_type, group_uuids in by_type.items():
            label = type_display[norm_type]
            if len(group_uuids) == 1:
                default_flags[group_uuids[0]] = True
            else:
                def_count = sum(1 for u in group_uuids if default_flags.get(u, False))
                if def_count == 0:
                    raise ValueError(
                        f"模型类别 [{label}] 选择了多个模型，必须指定 1 个默认模型"
                    )
                if def_count > 1:
                    raise ValueError(
                        f"模型类别 [{label}] 只能指定 1 个默认模型 (当前标记了 {def_count} 个)"
                    )

        return [(u, default_flags[u]) for u in ordered_uuids]

    async def _fetch_bound_models_by_agent_ids(
        self,
        conn: Any,
        agent_ids: List[uuid.UUID],
        *,
        include_config: bool = False,
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not agent_ids:
            return {}

        select_secret_cols = (
            ", p.api_url, p.api_key, p.config_payload" if include_config else ""
        )
        rows = await conn.fetch(
            f"""
            SELECT
                am.agent_id::text AS agent_id,
                am.is_default,
                p.id::text AS provider_id,
                p.name,
                p.is_local,
                p.model_type_id::text AS model_type_id,
                dt.item_code AS model_type,
                p.provider_brand_id::text AS provider_brand_id,
                db.item_code AS brand_name,
                p.api_protocol_id::text AS api_protocol_id,
                dp.item_code AS api_protocol,
                p.model_name,
                p.is_active
                {select_secret_cols}
            FROM ai_agent_models am
            JOIN ai_model_providers p ON am.provider_id = p.id
            JOIN sys_dictionaries dt ON p.model_type_id = dt.id
            LEFT JOIN sys_dictionaries db ON p.provider_brand_id = db.id
            LEFT JOIN sys_dictionaries dp ON p.api_protocol_id = dp.id
            WHERE am.agent_id = ANY($1::uuid[])
            ORDER BY dt.item_code ASC, am.is_default DESC, am.id ASC
            """,
            agent_ids,
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            aid = str(r["agent_id"])
            item: Dict[str, Any] = {
                "provider_id": str(r["provider_id"]),
                "name": r["name"],
                "is_local": bool(r["is_local"]),
                "model_type_id": str(r["model_type_id"]) if r["model_type_id"] else None,
                "model_type": str(r["model_type"]),
                "provider_brand_id": str(r["provider_brand_id"]) if r["provider_brand_id"] else None,
                "brand_name": str(r["brand_name"]) if r["brand_name"] else None,
                "api_protocol_id": str(r["api_protocol_id"]) if r["api_protocol_id"] else None,
                "api_protocol": str(r["api_protocol"]) if r["api_protocol"] else None,
                "model_name": str(r["model_name"] or ""),
                "is_active": bool(r["is_active"]),
                "is_default": bool(r["is_default"]),
            }
            if include_config:
                item["api_url"] = str(r["api_url"] or "")
                item["api_key"] = str(r["api_key"] or "")
                item["config_payload"] = BaseRepository.ensure_json_dict(
                    r["config_payload"]
                )
            grouped.setdefault(aid, []).append(item)
        return grouped

    async def _validate_tool_bindings(
        self,
        conn: Any,
        raw_tool_ids: List[str],
    ) -> List[uuid.UUID]:
        """校验智能体绑定的多对多 MCP 工具列表：必须存在且处于启用状态"""
        ordered_uuids: List[uuid.UUID] = []
        seen: set[uuid.UUID] = set()
        for tid_str in raw_tool_ids:
            clean = str(tid_str or "").strip()
            if not clean:
                continue
            tu = self.parse_required_uuid(clean, "tool_id")
            if tu not in seen:
                seen.add(tu)
                ordered_uuids.append(tu)

        if not ordered_uuids:
            return []

        rows = await conn.fetch(
            """
            SELECT id, name, is_active
            FROM ai_mcp
            WHERE id = ANY($1::uuid[])
            """,
            ordered_uuids,
        )
        found_map = {r["id"]: r for r in rows}
        missing = [str(u) for u in ordered_uuids if u not in found_map]
        if missing:
            raise ValueError(f"包含不存在的 MCP 工具 ID: {', '.join(missing)}")

        for u in ordered_uuids:
            r = found_map[u]
            if not r["is_active"]:
                raise ValueError(f"MCP 工具 [{r['name']}] 已停用，无法绑定到智能体")

        return ordered_uuids

    async def _fetch_bound_tools_by_agent_ids(
        self,
        conn: Any,
        agent_ids: List[uuid.UUID],
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not agent_ids:
            return {}

        rows = await conn.fetch(
            """
            SELECT
                amcp.agent_id::text AS agent_id,
                m.id::text AS tool_id,
                m.name,
                m.transport
            FROM ai_agent_mcp amcp
            JOIN ai_mcp m ON amcp.mcp_id = m.id
            WHERE amcp.agent_id = ANY($1::uuid[])
            ORDER BY m.name ASC, amcp.id ASC
            """,
            agent_ids,
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            aid = str(r["agent_id"])
            grouped.setdefault(aid, []).append(
                {
                    "tool_id": str(r["tool_id"]),
                    "name": str(r["name"]),
                    "transport": str(r["transport"]),
                }
            )
        return grouped

    @staticmethod
    async def _resolve_local_brand_entry(conn: Any) -> tuple[uuid.UUID, str]:
        row = await conn.fetchrow(
            """
            SELECT id, item_code
            FROM sys_dictionaries
            WHERE dict_type = 'ai_provider_brand'
              AND item_code = 'Local'
              AND is_active = TRUE
            LIMIT 1
            """
        )
        if not row:
            raise ValueError("数据字典 ai_provider_brand 中未找到启用的 Local 厂商项")
        return row["id"], str(row["item_code"])

    async def _fetch_bound_agents_by_provider_ids(
        self,
        conn: Any,
        provider_ids: List[uuid.UUID],
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not provider_ids:
            return {}

        rows = await conn.fetch(
            """
            SELECT
                am.provider_id::text AS provider_id,
                a.id::text AS agent_id,
                a.agent_code,
                a.name,
                a.is_active
            FROM ai_agent_models am
            JOIN ai_agents a ON am.agent_id = a.id
            WHERE am.provider_id = ANY($1::uuid[])
            ORDER BY a.name ASC, am.id ASC
            """,
            provider_ids,
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            pid = str(r["provider_id"])
            grouped.setdefault(pid, []).append(
                {
                    "agent_id": str(r["agent_id"]),
                    "agent_code": str(r["agent_code"]),
                    "name": str(r["name"]),
                    "is_active": bool(r["is_active"]),
                }
            )
        return grouped

    # ==========================================================================
    # 1. 模型服务商 CRUD (ai_model_providers: 支持云端与本地双模式，零 driver_name 依赖)
    # ==========================================================================
    async def list_model_providers(
        self,
        model_type: Optional[str] = None,
        model_type_id: Optional[str] = None,
        active_only: bool = False,
        search: Optional[str] = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        select_from_sql = """
        FROM ai_model_providers p
        JOIN sys_dictionaries dt ON p.model_type_id = dt.id
        LEFT JOIN sys_dictionaries db ON p.provider_brand_id = db.id
        LEFT JOIN sys_dictionaries dp ON p.api_protocol_id = dp.id
        """
        where_conds: List[str] = []
        params: List[Any] = []
        need_dt_join_in_count = False
        need_db_join_in_count = False

        if model_type_id and str(model_type_id).strip():
            mt_uuid = self.parse_required_uuid(model_type_id, "model_type_id")
            params.append(mt_uuid)
            where_conds.append(f"p.model_type_id = ${len(params)}")
        elif model_type and str(model_type).strip():
            params.append(model_type.strip().lower())
            where_conds.append(f"LOWER(dt.item_code) = ${len(params)}")
            need_dt_join_in_count = True

        if active_only:
            where_conds.append("p.is_active = TRUE")
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            sp = f"${len(params)}"
            where_conds.append(
                f"(p.name ILIKE {sp} OR COALESCE(p.model_name, '') ILIKE {sp} "
                f"OR COALESCE(db.item_code, '') ILIKE {sp} OR dt.item_code ILIKE {sp})"
            )
            need_dt_join_in_count = True
            need_db_join_in_count = True

        count_joins: List[str] = ["FROM ai_model_providers p"]
        if need_dt_join_in_count:
            count_joins.append("JOIN sys_dictionaries dt ON p.model_type_id = dt.id")
        if need_db_join_in_count:
            count_joins.append(
                "LEFT JOIN sys_dictionaries db ON p.provider_brand_id = db.id"
            )
        count_from_sql = " ".join(count_joins)
        where_sql = f" WHERE {' AND '.join(where_conds)}" if where_conds else ""

        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(
                    f"SELECT COUNT(*) {count_from_sql}{where_sql}", *params
                )
                or 0
            )
            limit_idx = len(params) + 1
            select_sql = f"""
            SELECT
                p.id::text AS id,
                p.name,
                p.model_type_id::text AS model_type_id,
                dt.item_code AS model_type,
                p.provider_brand_id::text AS provider_brand_id,
                db.item_code AS brand_name,
                p.api_protocol_id::text AS api_protocol_id,
                dp.item_code AS api_protocol,
                p.model_name,
                p.is_local,
                p.api_url,
                p.api_key,
                p.config_payload,
                p.is_active
            {select_from_sql}{where_sql}
            ORDER BY dt.item_code ASC, p.is_local DESC, p.id ASC
            LIMIT ${limit_idx} OFFSET ${limit_idx + 1}
            """
            rows = await conn.fetch(select_sql, *params, size, offset)
            prov_uuids = [uuid.UUID(str(r["id"])) for r in rows]
            agents_map = await self._fetch_bound_agents_by_provider_ids(conn, prov_uuids)
            items = []
            for r in rows:
                d = dict(r)
                d["agents"] = agents_map.get(str(r["id"]), [])
                items.append(self._format_provider_row(d))
            return total, items

    async def get_model_provider(self, provider_id: str) -> Optional[Dict[str, Any]]:
        prov_uuid = self.parse_optional_uuid(provider_id)
        if prov_uuid is None:
            return None
        sql = """
        SELECT
            p.id::text AS id,
            p.name,
            p.model_type_id::text AS model_type_id,
            dt.item_code AS model_type,
            p.provider_brand_id::text AS provider_brand_id,
            db.item_code AS brand_name,
            p.api_protocol_id::text AS api_protocol_id,
            dp.item_code AS api_protocol,
            p.model_name,
            p.is_local,
            p.api_url,
            p.api_key,
            p.config_payload,
            p.is_active
        FROM ai_model_providers p
        JOIN sys_dictionaries dt ON p.model_type_id = dt.id
        LEFT JOIN sys_dictionaries db ON p.provider_brand_id = db.id
        LEFT JOIN sys_dictionaries dp ON p.api_protocol_id = dp.id
        WHERE p.id = $1
        """
        async with self.acquire() as conn:
            row = await conn.fetchrow(sql, prov_uuid)
            if not row:
                return None
            agents_map = await self._fetch_bound_agents_by_provider_ids(conn, [prov_uuid])
            d = dict(row)
            d["agents"] = agents_map.get(str(row["id"]), [])
            return self._format_provider_row(d)

    async def create_model_provider(
        self,
        *,
        name: str,
        model_type_id: Optional[str] = None,
        model_type: Optional[str] = None,
        provider_brand_id: Optional[str] = None,
        api_protocol_id: Optional[str] = None,
        model_name: Optional[str] = None,
        is_local: bool = False,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        config_payload: Optional[Dict[str, Any]] = None,
        is_active: bool = True,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("模型名称 (name) 不能为空")

        op_uuid = self.parse_optional_uuid(operator_id)

        async with self.acquire() as conn:
            type_uuid, type_code = await self._resolve_model_type_entry(
                conn, model_type_id, model_type
            )
            norm_type = type_code.strip().lower()

            brand_uuid: Optional[uuid.UUID] = None
            brand_code: Optional[str] = None
            proto_uuid: Optional[uuid.UUID] = None
            proto_code: Optional[str] = None

            if is_local:
                final_model_name = (model_name or "").strip()
                if not final_model_name:
                    raise ValueError("本地模型必须填写模型标识 (model_name)")
                validate_local_model_subdir("/models", final_model_name)
                brand_uuid, brand_code = await self._resolve_local_brand_entry(conn)
                final_url = ""
                final_key = ""
                clean_payload = _sanitize_provider_payload(
                    config_payload, strip_cloud_redundant=False
                )
                await _validate_config_urls(clean_payload)
            else:
                if not provider_brand_id or not str(provider_brand_id).strip():
                    raise ValueError("云端模型必须选择厂商 (provider_brand_id)")
                brand_uuid, brand_code = await self._resolve_dict_entry(
                    conn, provider_brand_id, "ai_provider_brand", "provider_brand_id"
                )
                if norm_type in PROTOCOL_REQUIRED_TYPES:
                    if not api_protocol_id or not str(api_protocol_id).strip():
                        raise ValueError(
                            f"{norm_type.upper()} 云端模型必须选择兼容接口协议 (api_protocol_id)"
                        )
                    proto_uuid, proto_code = await self._resolve_dict_entry(
                        conn, api_protocol_id, "ai_llm_protocol", "api_protocol_id"
                    )

                final_model_name = (model_name or "").strip()
                if not final_model_name:
                    raise ValueError("云端模型必须填写模型标识 (model_name)")

                final_url = (api_url or "").strip()
                if not final_url:
                    raise ValueError("云端模型必须填写接口地址 (api_url)")

                final_key = (api_key or "").strip()
                if not final_key:
                    raise ValueError("云端模型必须填写 API Key (api_key)")

                clean_payload = _sanitize_provider_payload(
                    config_payload, strip_cloud_redundant=True
                )
                await _validate_config_urls(clean_payload, api_url=final_url)

            validate_provider_spec(
                {
                    "name": clean_name,
                    "model_type": norm_type,
                    "is_local": is_local,
                    "brand_name": brand_code,
                    "api_protocol": proto_code,
                    "model_name": final_model_name,
                    "api_url": final_url,
                    "api_key": final_key,
                    "config_payload": clean_payload,
                }
            )

            row = await conn.fetchrow(
                """
                INSERT INTO ai_model_providers (
                    name, model_type_id, provider_brand_id, api_protocol_id,
                    model_name, is_local, api_url, api_key,
                    config_payload, is_active, created_at, created_by, updated_at, updated_by
                ) VALUES (
                    $1, $2, $3, $4,
                    $5, $6, $7, $8,
                    $9::jsonb, $10, NOW(), $11, NOW(), $11
                )
                RETURNING id
                """,
                clean_name,
                type_uuid,
                brand_uuid,
                proto_uuid,
                final_model_name,
                bool(is_local),
                final_url,
                final_key,
                json.dumps(clean_payload),
                bool(is_active),
                op_uuid,
            )
            return self._format_provider_row(
                {
                    "id": row["id"],
                    "name": clean_name,
                    "model_type_id": type_uuid,
                    "model_type": type_code,
                    "provider_brand_id": brand_uuid,
                    "brand_name": brand_code,
                    "api_protocol_id": proto_uuid,
                    "api_protocol": proto_code,
                    "model_name": final_model_name,
                    "is_local": bool(is_local),
                    "api_url": final_url,
                    "api_key": final_key,
                    "config_payload": clean_payload,
                    "is_active": bool(is_active),
                }
            )

    async def update_model_provider(
        self,
        provider_id: str,
        *,
        name: Optional[str] = None,
        model_type_id: Optional[str] = None,
        model_type: Optional[str] = None,
        provider_brand_id: Optional[str] = None,
        api_protocol_id: Optional[str] = None,
        model_name: Optional[str] = None,
        is_local: Optional[bool] = None,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        config_payload: Optional[Dict[str, Any]] = None,
        is_active: Optional[bool] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        prov_uuid = self.parse_optional_uuid(provider_id)
        if prov_uuid is None:
            return None

        existing = await self.get_model_provider(provider_id)
        if not existing:
            return None

        effective_local = (
            bool(is_local)
            if is_local is not None
            else bool(existing.get("is_local", False))
        )
        effective_name = (
            name.strip()
            if name is not None
            else str(existing.get("name") or "").strip()
        )
        if not effective_name:
            raise ValueError("名称 (name) 不能为空")

        async with self.acquire() as conn:
            updates: List[str] = []
            params: List[Any] = []

            def _add_update(col: str, val: Any, cast: str = "") -> None:
                params.append(val)
                updates.append(f"{col} = ${len(params)}{cast}")

            if name is not None:
                _add_update("name", effective_name)

            effective_type_id = str(existing["model_type_id"])
            effective_type_display = str(existing["model_type"])
            effective_type_code = effective_type_display.strip().lower()
            if model_type_id is not None or model_type is not None:
                type_uuid, resolved_code = await self._resolve_model_type_entry(
                    conn, model_type_id, model_type
                )
                effective_type_id = str(type_uuid)
                effective_type_display = resolved_code
                effective_type_code = resolved_code.strip().lower()
                _add_update("model_type_id", type_uuid)

            if is_local is not None:
                _add_update("is_local", effective_local)

            effective_brand_id: Optional[str] = existing.get("provider_brand_id")
            effective_brand_code: Optional[str] = existing.get("brand_name")
            effective_proto_id: Optional[str] = existing.get("api_protocol_id")
            effective_proto_code: Optional[str] = existing.get("api_protocol")
            effective_model_name: str = str(existing.get("model_name") or "")
            effective_url: str = str(existing.get("api_url") or "")
            effective_key: str = str(existing.get("api_key") or "")
            effective_payload: Dict[str, Any] = dict(
                existing.get("config_payload") or {}
            )
            effective_active = (
                bool(is_active)
                if is_active is not None
                else bool(existing.get("is_active", True))
            )

            if effective_local:
                if model_name is not None:
                    clean_mname = model_name.strip()
                    if not clean_mname:
                        raise ValueError("本地模型必须填写模型标识 (model_name)")
                    effective_model_name = clean_mname
                    _add_update("model_name", effective_model_name)
                elif not effective_model_name:
                    raise ValueError("本地模型必须填写模型标识 (model_name)")

                validate_local_model_subdir("/models", effective_model_name)
                local_brand_uuid, local_brand_code = await self._resolve_local_brand_entry(conn)
                effective_brand_id = str(local_brand_uuid)
                effective_brand_code = local_brand_code
                effective_proto_id = None
                effective_proto_code = None
                effective_url = ""
                effective_key = ""
                if (
                    str(existing.get("provider_brand_id") or "") != effective_brand_id
                    or provider_brand_id is not None
                ):
                    _add_update("provider_brand_id", local_brand_uuid)
                if (
                    existing.get("api_protocol_id") is not None
                    or api_protocol_id is not None
                ):
                    updates.append("api_protocol_id = NULL")
                if existing.get("api_url") or api_url is not None:
                    _add_update("api_url", "")
                if existing.get("api_key") or api_key is not None:
                    _add_update("api_key", "")

                if config_payload is not None:
                    restored_payload = restore_masked_secrets(
                        config_payload, existing.get("config_payload")
                    )
                    effective_payload = _sanitize_provider_payload(
                        restored_payload, strip_cloud_redundant=False
                    )
                    await _validate_config_urls(effective_payload)
                    _add_update(
                        "config_payload",
                        json.dumps(effective_payload),
                        "::text::jsonb",
                    )
            else:
                if provider_brand_id is not None:
                    if not str(provider_brand_id).strip():
                        raise ValueError("云端模型必须选择厂商 (provider_brand_id)")
                    brand_uuid, effective_brand_code = await self._resolve_dict_entry(
                        conn, provider_brand_id, "ai_provider_brand", "provider_brand_id"
                    )
                    effective_brand_id = str(brand_uuid)
                    _add_update("provider_brand_id", brand_uuid)
                elif not effective_brand_id:
                    raise ValueError("云端模型必须选择厂商 (provider_brand_id)")

                if effective_type_code in PROTOCOL_REQUIRED_TYPES:
                    if api_protocol_id is not None and str(api_protocol_id).strip():
                        proto_uuid, effective_proto_code = await self._resolve_dict_entry(
                            conn, api_protocol_id, "ai_llm_protocol", "api_protocol_id"
                        )
                        effective_proto_id = str(proto_uuid)
                        _add_update("api_protocol_id", proto_uuid)
                    elif not effective_proto_id:
                        raise ValueError(
                            f"{effective_type_code.upper()} 云端模型必须选择兼容接口协议 (api_protocol_id)"
                        )
                else:
                    effective_proto_id = None
                    effective_proto_code = None
                    if (
                        existing.get("api_protocol_id") is not None
                        or api_protocol_id is not None
                    ):
                        updates.append("api_protocol_id = NULL")

                if model_name is not None:
                    effective_model_name = model_name.strip()
                    if not effective_model_name:
                        raise ValueError("云端模型标识 (model_name) 不能为空")
                    _add_update("model_name", effective_model_name)
                elif not effective_model_name:
                    raise ValueError("云端模型标识 (model_name) 不能为空")

                if api_url is not None:
                    effective_url = api_url.strip()
                    if not effective_url:
                        raise ValueError("云端模型接口地址 (api_url) 不能为空")
                    _add_update("api_url", effective_url)
                elif not effective_url:
                    raise ValueError("云端模型接口地址 (api_url) 不能为空")

                if api_key is not None and api_key.strip() not in ("", "***"):
                    effective_key = api_key.strip()
                    _add_update("api_key", effective_key)
                elif not effective_key:
                    raise ValueError("云端模型 API Key (api_key) 不能为空")

                if config_payload is not None:
                    restored_payload = restore_masked_secrets(
                        config_payload, existing.get("config_payload")
                    )
                    effective_payload = _sanitize_provider_payload(
                        restored_payload, strip_cloud_redundant=True
                    )
                    _add_update(
                        "config_payload",
                        json.dumps(effective_payload),
                        "::text::jsonb",
                    )

                if api_url is not None or config_payload is not None:
                    await _validate_config_urls(
                        effective_payload if config_payload is not None else None,
                        api_url=effective_url if api_url is not None else None,
                    )

            validate_provider_spec(
                {
                    "name": effective_name,
                    "model_type": effective_type_code,
                    "is_local": effective_local,
                    "brand_name": effective_brand_code,
                    "api_protocol": effective_proto_code,
                    "model_name": effective_model_name,
                    "api_url": effective_url,
                    "api_key": effective_key,
                    "config_payload": effective_payload,
                }
            )

            if is_active is not None:
                _add_update("is_active", effective_active)

            if not updates:
                return existing

            op_uuid = self.parse_optional_uuid(operator_id)
            if op_uuid is not None:
                _add_update("updated_by", op_uuid)
            updates.append("updated_at = NOW()")
            params.append(prov_uuid)

            res = await conn.execute(
                f"UPDATE ai_model_providers SET {', '.join(updates)} WHERE id = ${len(params)}",
                *params,
            )
            if "UPDATE 1" not in res:
                return None

        return self._format_provider_row(
            {
                "id": prov_uuid,
                "name": effective_name,
                "model_type_id": effective_type_id,
                "model_type": effective_type_display,
                "provider_brand_id": effective_brand_id,
                "brand_name": effective_brand_code,
                "api_protocol_id": effective_proto_id,
                "api_protocol": effective_proto_code,
                "model_name": effective_model_name,
                "is_local": effective_local,
                "api_url": effective_url,
                "api_key": effective_key,
                "config_payload": effective_payload,
                "is_active": effective_active,
                "agents": existing.get("agents") or [],
            }
        )

    async def update_provider_agents(
        self,
        provider_id: str,
        agent_ids: List[str],
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """反向全量同步指定模型提供商关联的智能体列表 (ai_agent_models)，自动维护各智能体同类别的默认主模型标记"""
        prov_uuid = self.parse_optional_uuid(provider_id)
        if prov_uuid is None:
            return None

        op_uuid = self.parse_optional_uuid(operator_id)
        target_uuids: List[uuid.UUID] = []
        seen: set[uuid.UUID] = set()
        for raw_aid in agent_ids or []:
            aid_uuid = self.parse_required_uuid(str(raw_aid), "agent_ids")
            if aid_uuid not in seen:
                seen.add(aid_uuid)
                target_uuids.append(aid_uuid)

        async with self.acquire() as conn:
            prov_row = await conn.fetchrow(
                "SELECT id, model_type_id FROM ai_model_providers WHERE id = $1",
                prov_uuid,
            )
            if not prov_row:
                return None
            model_type_id = prov_row["model_type_id"]

            if target_uuids:
                existing_agents = await conn.fetch(
                    "SELECT id FROM ai_agents WHERE id = ANY($1::uuid[])",
                    target_uuids,
                )
                found_ids = {r["id"] for r in existing_agents}
                missing_ids = [str(u) for u in target_uuids if u not in found_ids]
                if missing_ids:
                    raise ValueError(
                        f"存在无效的智能体 ID: {', '.join(missing_ids)}"
                    )

            async with conn.transaction():
                cur_rows = await conn.fetch(
                    "SELECT agent_id FROM ai_agent_models WHERE provider_id = $1",
                    prov_uuid,
                )
                cur_set = {r["agent_id"] for r in cur_rows}
                target_set = set(target_uuids)

                to_remove = list(cur_set - target_set)
                to_add = [u for u in target_uuids if u not in cur_set]

                if to_remove:
                    removed_rows = await conn.fetch(
                        """
                        DELETE FROM ai_agent_models
                        WHERE provider_id = $1 AND agent_id = ANY($2::uuid[])
                        RETURNING agent_id, is_default
                        """,
                        prov_uuid,
                        to_remove,
                    )
                    for r in removed_rows:
                        if not r["is_default"]:
                            continue
                        # 若移除的是该智能体同类别的默认主模型，自动将同类别剩余首个模型提升为默认
                        await conn.execute(
                            """
                            UPDATE ai_agent_models
                            SET is_default = TRUE
                            WHERE id = (
                                SELECT am.id
                                FROM ai_agent_models am
                                JOIN ai_model_providers p ON am.provider_id = p.id
                                WHERE am.agent_id = $1
                                  AND p.model_type_id = $2
                                ORDER BY am.created_at ASC, am.id ASC
                                LIMIT 1
                            )
                            """,
                            r["agent_id"],
                            model_type_id,
                        )

                for aid in to_add:
                    has_default = await conn.fetchval(
                        """
                        SELECT 1
                        FROM ai_agent_models am
                        JOIN ai_model_providers p ON am.provider_id = p.id
                        WHERE am.agent_id = $1
                          AND p.model_type_id = $2
                          AND am.is_default = TRUE
                        LIMIT 1
                        """,
                        aid,
                        model_type_id,
                    )
                    await conn.execute(
                        """
                        INSERT INTO ai_agent_models (
                            agent_id, provider_id, is_default, created_at, created_by
                        ) VALUES ($1, $2, $3, NOW(), $4)
                        ON CONFLICT (agent_id, provider_id) DO NOTHING
                        """,
                        aid,
                        prov_uuid,
                        not bool(has_default),
                        op_uuid,
                    )

        return await self.get_model_provider(provider_id)

    async def delete_model_provider(self, provider_id: str) -> bool:
        """删除模型提供商。若有智能体在 ai_agent_models 中引用该提供商，则抛出 ValueError 阻止删除。"""
        prov_uuid = self.parse_optional_uuid(provider_id)
        if prov_uuid is None:
            return False
        check_sql = """
        SELECT a.name, a.agent_code
        FROM ai_agents a
        JOIN ai_agent_models am ON am.agent_id = a.id
        WHERE am.provider_id = $1
        ORDER BY a.name ASC
        """
        async with self.acquire() as conn:
            used_agents = await conn.fetch(check_sql, prov_uuid)
            if used_agents:
                agent_names = [str(r["name"] or r["agent_code"]) for r in used_agents]
                raise ValueError(
                    f"无法删除该模型提供商: 正在被智能体 [{', '.join(agent_names)}] 引用使用中，请先在智能体配置中解除绑定。"
                )

            res = await conn.execute(
                "DELETE FROM ai_model_providers WHERE id = $1", prov_uuid
            )
            return "DELETE 1" in res

    async def test_model_provider_connection(
        self,
        *,
        provider_id: Optional[str] = None,
        is_local: bool = False,
        name: Optional[str] = None,
        model_type_id: str,
        provider_brand_id: Optional[str] = None,
        api_protocol_id: Optional[str] = None,
        model_name: Optional[str] = None,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        config_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """在不落库的前提下统一委托 ProviderFactory + provider.test_connection() 执行端到端探活"""
        async with self.acquire() as conn:
            _, type_code = await self._resolve_dict_entry(
                conn, model_type_id, "ai_model_type", "model_type_id"
            )
            norm_type = type_code.strip().lower()
            brand_code: Optional[str] = None
            proto_code: Optional[str] = None

            if not is_local:
                if not provider_brand_id or not str(provider_brand_id).strip():
                    raise ValueError("厂商 (provider_brand_id) 不能为空")
                _, brand_code = await self._resolve_dict_entry(
                    conn, provider_brand_id, "ai_provider_brand", "provider_brand_id"
                )
                if norm_type in PROTOCOL_REQUIRED_TYPES:
                    if not api_protocol_id or not str(api_protocol_id).strip():
                        raise ValueError(f"{norm_type.upper()} 云端模型必须选择兼容接口协议")
                    _, proto_code = await self._resolve_dict_entry(
                        conn, api_protocol_id, "ai_llm_protocol", "api_protocol_id"
                    )

        existing: Optional[Dict[str, Any]] = None
        need_existing = bool(
            provider_id
            and str(provider_id).strip()
            and (
                (not is_local and (api_key or "").strip() in ("", "***"))
                or _contains_masked_marker(config_payload)
            )
        )
        if need_existing and provider_id:
            existing = await self.get_model_provider(provider_id)

        restored_payload = (
            restore_masked_secrets(config_payload, existing.get("config_payload"))
            if (existing and config_payload is not None)
            else config_payload
        )

        sys_cfg = load_typed_config()
        if is_local:
            clean_local_model = (model_name or "").strip()
            if not clean_local_model:
                raise ValueError("本地模型标识 (model_name) 不能为空")
            clean_payload = _sanitize_provider_payload(
                restored_payload, strip_cloud_redundant=False
            )
            spec = ProviderSpec.from_dict(
                {
                    "name": (name or "").strip() or clean_local_model,
                    "model_type": norm_type,
                    "is_local": True,
                    "brand_name": "Local",
                    "model_name": clean_local_model,
                    "config_payload": clean_payload,
                },
                system_config=sys_cfg,
                validate_local_path=True,
            )
            validate_provider_spec(spec)
        else:
            clean_model_name = (model_name or "").strip()
            if not clean_model_name:
                raise ValueError("模型标识 (model_name) 不能为空")
            clean_url = (api_url or "").strip()
            if not clean_url:
                raise ValueError("接口地址 (api_url) 不能为空")

            effective_key = (api_key or "").strip()
            if effective_key in ("", "***") and existing:
                effective_key = str(existing.get("api_key") or "").strip()
            if not effective_key:
                raise ValueError("API Key 不能为空")

            clean_payload = _sanitize_provider_payload(
                restored_payload, strip_cloud_redundant=True
            )
            await _validate_config_urls(clean_payload, api_url=clean_url)
            spec = validate_provider_spec(
                {
                    "model_type": norm_type,
                    "is_local": False,
                    "brand_name": brand_code,
                    "api_protocol": proto_code,
                    "model_name": clean_model_name,
                    "api_url": clean_url,
                    "api_key": effective_key,
                    "config_payload": clean_payload,
                },
                system_config=sys_cfg,
            )

        t0 = time.monotonic()
        provider_inst = create_provider(spec, system_config=sys_cfg)
        try:
            detail = await provider_inst.test_connection()
        finally:
            if hasattr(provider_inst, "close"):
                await provider_inst.close()

        latency_ms = int((time.monotonic() - t0) * 1000)
        return {"ok": True, "latency_ms": latency_ms, "detail": detail}

    # ==========================================================================
    # 1.5 MCP 工具注册库 CRUD (ai_mcp: 支持 streamable-http / sse / stdio)
    # ==========================================================================
    async def _fetch_bound_agents_by_mcp_ids(
        self,
        conn: Any,
        mcp_ids: List[uuid.UUID],
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not mcp_ids:
            return {}

        rows = await conn.fetch(
            """
            SELECT
                amcp.mcp_id::text AS mcp_id,
                a.id::text AS agent_id,
                a.agent_code,
                a.name,
                a.is_active
            FROM ai_agent_mcp amcp
            JOIN ai_agents a ON amcp.agent_id = a.id
            WHERE amcp.mcp_id = ANY($1::uuid[])
            ORDER BY a.name ASC, amcp.id ASC
            """,
            mcp_ids,
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            mid = str(r["mcp_id"])
            grouped.setdefault(mid, []).append(
                {
                    "agent_id": str(r["agent_id"]),
                    "agent_code": str(r["agent_code"]),
                    "name": str(r["name"]),
                    "is_active": bool(r["is_active"]),
                }
            )
        return grouped

    async def list_mcp_tools(
        self,
        transport: Optional[str] = None,
        active_only: bool = False,
        search: Optional[str] = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        where_conds: List[str] = []
        params: List[Any] = []

        if transport and str(transport).strip():
            norm_tp = _normalize_mcp_transport(transport)
            params.append(norm_tp)
            where_conds.append(f"t.transport = ${len(params)}")
        if active_only:
            where_conds.append("t.is_active = TRUE")
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            sp = f"${len(params)}"
            where_conds.append(
                f"(t.name ILIKE {sp} OR COALESCE(t.endpoint_url, '') ILIKE {sp} OR t.transport ILIKE {sp})"
            )

        where_sql = f" WHERE {' AND '.join(where_conds)}" if where_conds else ""
        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(
                    f"SELECT COUNT(*) FROM ai_mcp t{where_sql}", *params
                )
                or 0
            )
            limit_idx = len(params) + 1
            rows = await conn.fetch(
                f"""
                SELECT
                    t.id::text AS id,
                    t.name,
                    t.transport,
                    t.endpoint_url,
                    t.auth_token,
                    t.config_payload,
                    t.is_active
                FROM ai_mcp t{where_sql}
                ORDER BY t.name ASC, t.id ASC
                LIMIT ${limit_idx} OFFSET ${limit_idx + 1}
                """,
                *params,
                size,
                offset,
            )
            tool_uuids = [uuid.UUID(str(r["id"])) for r in rows]
            agents_map = await self._fetch_bound_agents_by_mcp_ids(conn, tool_uuids)
            items = []
            for r in rows:
                d = dict(r)
                d["agents"] = agents_map.get(str(r["id"]), [])
                items.append(self._format_mcp_tool_row(d))
            return total, items

    async def get_mcp_tool(self, tool_id: str) -> Optional[Dict[str, Any]]:
        tool_uuid = self.parse_optional_uuid(tool_id)
        if tool_uuid is None:
            return None
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    t.id::text AS id,
                    t.name,
                    t.transport,
                    t.endpoint_url,
                    t.auth_token,
                    t.config_payload,
                    t.is_active
                FROM ai_mcp t
                WHERE t.id = $1
                """,
                tool_uuid,
            )
            if not row:
                return None
            agents_map = await self._fetch_bound_agents_by_mcp_ids(conn, [tool_uuid])
            d = dict(row)
            d["agents"] = agents_map.get(str(row["id"]), [])
            return self._format_mcp_tool_row(d)

    async def _validate_mcp_tool_fields(
        self,
        *,
        name: str,
        transport: str,
        endpoint_url: str,
        config_payload: Optional[Dict[str, Any]],
    ) -> Tuple[str, str, str, Dict[str, Any]]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("MCP 工具名称 (name) 不能为空")
        norm_tp = _normalize_mcp_transport(transport)
        raw_payload = BaseRepository.ensure_json_dict(config_payload)

        if norm_tp == "stdio":
            if not _is_stdio_mcp_enabled():
                raise ValueError(
                    "安全拦截：当前环境配置 (server.allow_stdio_mcp=false) 禁止配置 stdio 类型的本地子进程 MCP 工具"
                )
            cmd = str(raw_payload.get("command") or "").strip()
            if not cmd:
                raise ValueError("stdio 类型的 MCP 工具必须在扩展配置 (config_payload) 中指定 command")
            raw_args = raw_payload.get("args", [])
            if raw_args is not None and (
                not isinstance(raw_args, list)
                or not all(isinstance(a, str) for a in raw_args)
            ):
                raise ValueError("stdio MCP 扩展配置中的 args 必须为字符串数组")
            clean_payload = _sanitize_mcp_payload(norm_tp, raw_payload)
            await _validate_config_urls(clean_payload)
            return clean_name, norm_tp, "", clean_payload

        final_url = (endpoint_url or "").strip()
        if not final_url:
            raise ValueError(f"{norm_tp} 类型的 MCP 工具必须填写服务端点地址 (endpoint_url)")
        clean_payload = _sanitize_mcp_payload(norm_tp, raw_payload)
        await _validate_config_urls(clean_payload, api_url=final_url)
        return clean_name, norm_tp, final_url, clean_payload

    async def create_mcp_tool(
        self,
        *,
        name: str,
        transport: str = "streamable-http",
        endpoint_url: Optional[str] = "",
        auth_token: Optional[str] = "",
        config_payload: Optional[Dict[str, Any]] = None,
        is_active: bool = True,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_name, norm_tp, final_url, clean_payload = await self._validate_mcp_tool_fields(
            name=name,
            transport=transport,
            endpoint_url=endpoint_url or "",
            config_payload=config_payload,
        )
        final_token = "" if norm_tp == "stdio" else (auth_token or "").strip()
        op_uuid = self.parse_optional_uuid(operator_id)

        async with self.acquire() as conn:
            dup = await conn.fetchval(
                "SELECT 1 FROM ai_mcp WHERE name = $1", clean_name
            )
            if dup:
                raise ValueError(f"MCP 工具名称 [{clean_name}] 已存在")

            row = await conn.fetchrow(
                """
                INSERT INTO ai_mcp (
                    name, transport, endpoint_url, auth_token,
                    config_payload, is_active, created_at, created_by, updated_at, updated_by
                ) VALUES (
                    $1, $2, $3, $4,
                    $5::jsonb, $6, NOW(), $7, NOW(), $7
                )
                RETURNING id
                """,
                clean_name,
                norm_tp,
                final_url,
                final_token,
                json.dumps(clean_payload),
                bool(is_active),
                op_uuid,
            )
            return self._format_mcp_tool_row(
                {
                    "id": row["id"],
                    "name": clean_name,
                    "transport": norm_tp,
                    "endpoint_url": final_url,
                    "auth_token": final_token,
                    "config_payload": clean_payload,
                    "is_active": bool(is_active),
                }
            )

    async def update_mcp_tool(
        self,
        tool_id: str,
        *,
        name: Optional[str] = None,
        transport: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        auth_token: Optional[str] = None,
        config_payload: Optional[Dict[str, Any]] = None,
        is_active: Optional[bool] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        tool_uuid = self.parse_optional_uuid(tool_id)
        if tool_uuid is None:
            return None
        existing = await self.get_mcp_tool(tool_id)
        if not existing:
            return None

        eff_name = name if name is not None else existing["name"]
        eff_tp = transport if transport is not None else existing["transport"]
        eff_url = (
            endpoint_url if endpoint_url is not None else existing.get("endpoint_url", "")
        )
        eff_payload = (
            restore_masked_secrets(config_payload, existing.get("config_payload"))
            if config_payload is not None
            else existing.get("config_payload") or {}
        )

        clean_name, norm_tp, final_url, clean_payload = await self._validate_mcp_tool_fields(
            name=eff_name,
            transport=eff_tp,
            endpoint_url=eff_url,
            config_payload=eff_payload,
        )

        if norm_tp == "stdio":
            final_token = ""
        elif auth_token is None or auth_token.strip() == "***":
            final_token = str(existing.get("auth_token") or "")
        else:
            final_token = auth_token.strip()

        eff_active = bool(is_active) if is_active is not None else bool(existing["is_active"])
        op_uuid = self.parse_optional_uuid(operator_id)

        async with self.acquire() as conn:
            if clean_name != existing["name"]:
                dup = await conn.fetchval(
                    "SELECT 1 FROM ai_mcp WHERE name = $1 AND id <> $2",
                    clean_name,
                    tool_uuid,
                )
                if dup:
                    raise ValueError(f"MCP 工具名称 [{clean_name}] 已被其他工具占用")

            res = await conn.execute(
                """
                UPDATE ai_mcp
                SET name = $1,
                    transport = $2,
                    endpoint_url = $3,
                    auth_token = $4,
                    config_payload = $5::jsonb,
                    is_active = $6,
                    updated_at = NOW(),
                    updated_by = COALESCE($7, updated_by)
                WHERE id = $8
                """,
                clean_name,
                norm_tp,
                final_url,
                final_token,
                json.dumps(clean_payload),
                eff_active,
                op_uuid,
                tool_uuid,
            )
            if "UPDATE 1" not in res:
                return None

        return self._format_mcp_tool_row(
            {
                "id": tool_uuid,
                "name": clean_name,
                "transport": norm_tp,
                "endpoint_url": final_url,
                "auth_token": final_token,
                "config_payload": clean_payload,
                "is_active": eff_active,
                "agents": existing.get("agents") or [],
            }
        )

    async def update_mcp_tool_agents(
        self,
        tool_id: str,
        agent_ids: List[str],
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """反向全量同步指定 MCP 工具关联的智能体列表 (ai_agent_mcp)"""
        tool_uuid = self.parse_optional_uuid(tool_id)
        if tool_uuid is None:
            return None

        op_uuid = self.parse_optional_uuid(operator_id)
        target_uuids: List[uuid.UUID] = []
        seen: set[uuid.UUID] = set()
        for raw_aid in agent_ids or []:
            aid_uuid = self.parse_required_uuid(str(raw_aid), "agent_ids")
            if aid_uuid not in seen:
                seen.add(aid_uuid)
                target_uuids.append(aid_uuid)

        async with self.acquire() as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM ai_mcp WHERE id = $1",
                tool_uuid,
            )
            if not exists:
                return None

            if target_uuids:
                existing_agents = await conn.fetch(
                    "SELECT id FROM ai_agents WHERE id = ANY($1::uuid[])",
                    target_uuids,
                )
                found_ids = {r["id"] for r in existing_agents}
                missing_ids = [str(u) for u in target_uuids if u not in found_ids]
                if missing_ids:
                    raise ValueError(
                        f"存在无效的智能体 ID: {', '.join(missing_ids)}"
                    )

            async with conn.transaction():
                cur_rows = await conn.fetch(
                    "SELECT agent_id FROM ai_agent_mcp WHERE mcp_id = $1",
                    tool_uuid,
                )
                cur_set = {r["agent_id"] for r in cur_rows}
                target_set = set(target_uuids)

                to_remove = list(cur_set - target_set)
                to_add = [u for u in target_uuids if u not in cur_set]

                if to_remove:
                    await conn.execute(
                        "DELETE FROM ai_agent_mcp WHERE mcp_id = $1 AND agent_id = ANY($2::uuid[])",
                        tool_uuid,
                        to_remove,
                    )

                for aid in to_add:
                    await conn.execute(
                        """
                        INSERT INTO ai_agent_mcp (agent_id, mcp_id, created_at, created_by)
                        VALUES ($1, $2, NOW(), $3)
                        ON CONFLICT (agent_id, mcp_id) DO NOTHING
                        """,
                        aid,
                        tool_uuid,
                        op_uuid,
                    )

        return await self.get_mcp_tool(tool_id)

    async def delete_mcp_tool(self, tool_id: str) -> bool:
        """删除 MCP 工具。若有智能体在 ai_agent_mcp 中引用该工具，则抛出 ValueError 阻止删除。"""
        tool_uuid = self.parse_optional_uuid(tool_id)
        if tool_uuid is None:
            return False

        check_sql = """
        SELECT a.name, a.agent_code
        FROM ai_agents a
        JOIN ai_agent_mcp amcp ON amcp.agent_id = a.id
        WHERE amcp.mcp_id = $1
        ORDER BY a.name ASC
        """
        async with self.acquire() as conn:
            used_agents = await conn.fetch(check_sql, tool_uuid)
            if used_agents:
                agent_names = [str(r["name"] or r["agent_code"]) for r in used_agents]
                raise ValueError(
                    f"无法删除该 MCP 工具: 正在被智能体 [{', '.join(agent_names)}] 引用使用中，请先在智能体配置中解除绑定。"
                )
            res = await conn.execute("DELETE FROM ai_mcp WHERE id = $1", tool_uuid)
            return "DELETE 1" in res

    async def test_mcp_tool_connection(
        self,
        *,
        tool_id: Optional[str] = None,
        transport: str = "streamable-http",
        endpoint_url: Optional[str] = "",
        auth_token: Optional[str] = "",
        config_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """在不修改数据库的前提下启动临时 ServerMCPClient 执行端到端握手并拉取可用工具列表"""
        from core.ai.tools.server_mcp.mcp_client import ServerMCPClient

        existing: Optional[Dict[str, Any]] = None
        if tool_id and str(tool_id).strip():
            existing = await self.get_mcp_tool(tool_id)

        restored_payload = (
            restore_masked_secrets(config_payload, existing.get("config_payload"))
            if (existing and config_payload is not None)
            else config_payload
        )

        _, norm_tp, final_url, clean_payload = await self._validate_mcp_tool_fields(
            name=existing["name"] if existing else "mcp-probe",
            transport=transport,
            endpoint_url=endpoint_url or "",
            config_payload=restored_payload,
        )

        eff_token = (auth_token or "").strip()
        if eff_token == "***" and existing:
            eff_token = str(existing.get("auth_token") or "").strip()
        elif norm_tp == "stdio":
            eff_token = ""

        runtime_cfg = _build_mcp_runtime_config(
            transport=norm_tp,
            endpoint_url=final_url,
            auth_token=eff_token,
            config_payload=clean_payload,
        )

        t0 = time.monotonic()
        client = ServerMCPClient(runtime_cfg)
        try:
            await asyncio.wait_for(client.initialize(), timeout=15.0)
            tools = client.get_available_tools()
            tool_names = [
                str((t.get("function") or {}).get("name") or "")
                for t in tools
                if isinstance(t, dict)
            ]
            tool_names = [n for n in tool_names if n]
        finally:
            await client.cleanup()

        latency_ms = int((time.monotonic() - t0) * 1000)
        preview = ", ".join(tool_names[:8]) + ("..." if len(tool_names) > 8 else "")
        detail = (
            f"MCP 握手成功 ({norm_tp})，共发现 {len(tool_names)} 个工具"
            + (f": [{preview}]" if preview else "")
        )
        return {"ok": True, "latency_ms": latency_ms, "detail": detail}

    # ==========================================================================
    # 2. 智能体与多对多模型/MCP关联 CRUD (ai_agents + ai_agent_models + ai_agent_mcp)
    # ==========================================================================
    async def list_agents(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
        active_only: bool = False,
    ) -> tuple[int, List[Dict[str, Any]]]:
        offset = (page - 1) * size
        where_conds: List[str] = []
        params: List[Any] = []
        if active_only:
            where_conds.append("a.is_active = TRUE")
        if search and search.strip():
            params.append(f"%{search.strip()}%")
            sp = f"${len(params)}"
            where_conds.append(
                f"(a.name ILIKE {sp} OR a.agent_code ILIKE {sp} OR COALESCE(a.system_prompt, '') ILIKE {sp})"
            )

        where_sql = f" WHERE {' AND '.join(where_conds)}" if where_conds else ""
        async with self.acquire() as conn:
            total = int(
                await conn.fetchval(
                    f"SELECT COUNT(*) FROM ai_agents a{where_sql}", *params
                )
                or 0
            )
            limit_idx = len(params) + 1
            rows = await conn.fetch(
                f"""
                SELECT
                    a.id, a.agent_code, a.name,
                    a.system_prompt, a.interaction_config, a.is_active
                FROM ai_agents a{where_sql}
                ORDER BY a.id ASC
                LIMIT ${limit_idx} OFFSET ${limit_idx + 1}
                """,
                *params,
                size,
                offset,
            )
            agent_uuids = [r["id"] for r in rows]
            models_map = await self._fetch_bound_models_by_agent_ids(conn, agent_uuids)
            tools_map = await self._fetch_bound_tools_by_agent_ids(conn, agent_uuids)
            return total, [
                self._format_admin_agent_row(
                    dict(r),
                    models_map.get(str(r["id"]), []),
                    tools_map.get(str(r["id"]), []),
                )
                for r in rows
            ]

    async def get_agent_admin(self, agent_id: str) -> Optional[Dict[str, Any]]:
        agent_uuid = self.parse_optional_uuid(agent_id)
        if agent_uuid is None:
            return None
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    a.id, a.agent_code, a.name,
                    a.system_prompt, a.interaction_config, a.is_active
                FROM ai_agents a
                WHERE a.id = $1
                """,
                agent_uuid,
            )
            if not row:
                return None
            models_map = await self._fetch_bound_models_by_agent_ids(
                conn, [agent_uuid]
            )
            tools_map = await self._fetch_bound_tools_by_agent_ids(
                conn, [agent_uuid]
            )
            aid_str = str(row["id"])
            return self._format_admin_agent_row(
                dict(row),
                models_map.get(aid_str, []),
                tools_map.get(aid_str, []),
            )

    async def get_agent_with_providers(
        self,
        agent_id: Optional[str] = None,
        agent_code: Optional[str] = None,
        active_only: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        获取智能体及其关联模型的完整运行时配置（单一事实源：ai_agent_models）：
        输出 models_by_type (各模型类别的默认主模型) 与 model_candidates (按主模型优先排序的完整容灾候选链)。
        """
        if agent_id is None and not agent_code:
            raise ValueError(
                "get_agent_with_providers 必须显式指定 agent_id 或 agent_code"
            )

        where_conds: List[str] = []
        params: List[Any] = []
        if agent_id is not None:
            agent_uuid = self.parse_optional_uuid(agent_id)
            if agent_uuid is None:
                return None
            params.append(agent_uuid)
            where_conds.append(f"a.id = ${len(params)}")
        elif agent_code:
            params.append(agent_code)
            where_conds.append(f"a.agent_code = ${len(params)}")

        if active_only:
            where_conds.append("a.is_active = TRUE")

        where_sql = " AND ".join(where_conds)
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                f"""
                SELECT
                    a.id, a.agent_code, a.name,
                    a.system_prompt, a.interaction_config, a.is_active
                FROM ai_agents a
                WHERE {where_sql}
                """,
                *params,
            )
            if not row:
                return None

            agent_uuid = row["id"]
            models_map = await self._fetch_bound_models_by_agent_ids(
                conn, [agent_uuid], include_config=True
            )
            bound_list = models_map.get(str(agent_uuid), [])

            model_candidates: Dict[str, List[Dict[str, Any]]] = {}
            models_by_type: Dict[str, Dict[str, Any]] = {}
            for m in bound_list:
                if not m.get("is_active", True):
                    continue
                mt = str(m.get("model_type") or "").strip().lower()
                model_candidates.setdefault(mt, []).append(m)
                if mt not in models_by_type or m.get("is_default"):
                    models_by_type[mt] = m

            icfg = BaseRepository.ensure_json_dict(row["interaction_config"])
            has_s2s = "s2s" in models_by_type
            has_vad = "vad" in models_by_type
            pipeline_type = "s2s" if (has_s2s and not has_vad) else "local"

            aid_str = str(agent_uuid)
            return {
                "id": aid_str,
                "agent_code": row["agent_code"],
                "name": row["name"],
                "system_prompt": row["system_prompt"] or "",
                "interaction_config": icfg,
                "welcome_msg": icfg.get("welcome_msg", ""),
                "ending_msg": icfg.get("ending_msg", ""),
                "wakeup_words": list(icfg.get("wakeup_words") or []),
                "exit_commands": list(icfg.get("exit_commands") or []),
                "enable_greeting": bool(icfg.get("enable_greeting", True)),
                "is_active": bool(row["is_active"]),
                "pipeline_type": pipeline_type,
                "models_by_type": models_by_type,
                "model_candidates": model_candidates,
            }

    @staticmethod
    def _coerce_raw_bindings(
        provider_ids: Optional[List[str]] = None,
        model_bindings: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[List[Dict[str, Any]]]:
        if model_bindings is not None:
            return list(model_bindings)
        if provider_ids is not None:
            return [{"provider_id": pid, "is_default": False} for pid in provider_ids]
        return None

    async def create_agent(
        self,
        agent_code: str,
        name: str,
        system_prompt: str = "",
        interaction_config: Optional[Dict[str, Any]] = None,
        is_active: bool = True,
        provider_ids: Optional[List[str]] = None,
        model_bindings: Optional[List[Dict[str, Any]]] = None,
        tool_ids: Optional[List[str]] = None,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_code = (agent_code or "").strip()
        if not clean_code:
            raise ValueError("智能体编码 (agent_code) 不能为空")
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("智能体名称 (name) 不能为空")

        icfg = BaseRepository.ensure_json_dict(interaction_config)
        op_uuid = self.parse_optional_uuid(operator_id)
        raw_bindings = self._coerce_raw_bindings(provider_ids, model_bindings) or []

        async with self.acquire() as conn:
            validated_bindings = await self._normalize_and_validate_model_bindings(
                conn, raw_bindings
            )
            validated_tools = await self._validate_tool_bindings(
                conn, list(tool_ids or [])
            )
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    INSERT INTO ai_agents (
                        agent_code, name, system_prompt, interaction_config, is_active,
                        created_at, created_by, updated_at, updated_by
                    ) VALUES (
                        $1, $2, $3, $4::jsonb, $5,
                        NOW(), $6, NOW(), $6
                    )
                    RETURNING id, agent_code, name, system_prompt, interaction_config, is_active
                    """,
                    clean_code,
                    clean_name,
                    system_prompt,
                    json.dumps(icfg),
                    bool(is_active),
                    op_uuid,
                )
                new_agent_uuid = row["id"]
                if validated_bindings:
                    await conn.executemany(
                        """
                        INSERT INTO ai_agent_models (
                            agent_id, provider_id, is_default, created_at, created_by
                        )
                        VALUES ($1, $2, $3, NOW(), $4)
                        """,
                        [
                            (new_agent_uuid, pu, is_def, op_uuid)
                            for pu, is_def in validated_bindings
                        ],
                    )
                if validated_tools:
                    await conn.executemany(
                        """
                        INSERT INTO ai_agent_mcp (
                            agent_id, mcp_id, created_at, created_by
                        )
                        VALUES ($1, $2, NOW(), $3)
                        """,
                        [(new_agent_uuid, tu, op_uuid) for tu in validated_tools],
                    )

            aid_str = str(new_agent_uuid)
            models_list = (
                (await self._fetch_bound_models_by_agent_ids(conn, [new_agent_uuid])).get(
                    aid_str, []
                )
                if validated_bindings
                else []
            )
            tools_list = (
                (await self._fetch_bound_tools_by_agent_ids(conn, [new_agent_uuid])).get(
                    aid_str, []
                )
                if validated_tools
                else []
            )
            return self._format_admin_agent_row(dict(row), models_list, tools_list)

    async def update_agent(
        self,
        agent_id: str,
        agent_code: Optional[str] = None,
        name: Optional[str] = None,
        system_prompt: Optional[str] = None,
        welcome_msg: Optional[str] = None,
        interaction_config: Optional[Dict[str, Any]] = None,
        is_active: Optional[bool] = None,
        provider_ids: Optional[List[str]] = None,
        model_bindings: Optional[List[Dict[str, Any]]] = None,
        tool_ids: Optional[List[str]] = None,
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        agent_uuid = self.parse_optional_uuid(agent_id)
        if agent_uuid is None:
            return None

        op_uuid = self.parse_optional_uuid(operator_id)

        async with self.acquire() as conn:
            existing_row = await conn.fetchrow(
                """
                SELECT id, agent_code, name, system_prompt, interaction_config, is_active
                FROM ai_agents
                WHERE id = $1
                """,
                agent_uuid,
            )
            if not existing_row:
                return None

            raw_bindings = self._coerce_raw_bindings(provider_ids, model_bindings)
            validated_bindings: Optional[List[Tuple[uuid.UUID, bool]]] = None
            if raw_bindings is not None:
                validated_bindings = await self._normalize_and_validate_model_bindings(
                    conn, raw_bindings
                )

            validated_tools: Optional[List[uuid.UUID]] = None
            if tool_ids is not None:
                validated_tools = await self._validate_tool_bindings(
                    conn, list(tool_ids)
                )

            merged_icfg: Optional[Dict[str, Any]] = interaction_config
            if welcome_msg is not None and merged_icfg is None:
                merged_icfg = dict(
                    BaseRepository.ensure_json_dict(existing_row["interaction_config"])
                )
                merged_icfg["welcome_msg"] = welcome_msg

            updates: List[str] = []
            params: List[Any] = []
            if agent_code is not None:
                clean_code = agent_code.strip()
                if not clean_code:
                    raise ValueError("智能体编码 (agent_code) 不能为空")
                params.append(clean_code)
                updates.append(f"agent_code = ${len(params)}")
            if name is not None:
                clean_name = name.strip()
                if not clean_name:
                    raise ValueError("智能体名称 (name) 不能为空")
                params.append(clean_name)
                updates.append(f"name = ${len(params)}")
            if system_prompt is not None:
                params.append(system_prompt)
                updates.append(f"system_prompt = ${len(params)}")
            if is_active is not None:
                params.append(bool(is_active))
                updates.append(f"is_active = ${len(params)}")
            if merged_icfg is not None:
                params.append(json.dumps(merged_icfg))
                updates.append(f"interaction_config = ${len(params)}::jsonb")

            latest_row = existing_row
            async with conn.transaction():
                if (
                    updates
                    or validated_bindings is not None
                    or validated_tools is not None
                ):
                    if op_uuid is not None:
                        params.append(op_uuid)
                        updates.append(f"updated_by = ${len(params)}")
                    updates.append("updated_at = NOW()")
                    params.append(agent_uuid)
                    updated_row = await conn.fetchrow(
                        f"""
                        UPDATE ai_agents
                        SET {', '.join(updates)}
                        WHERE id = ${len(params)}
                        RETURNING id, agent_code, name, system_prompt, interaction_config, is_active
                        """,
                        *params,
                    )
                    if updated_row:
                        latest_row = updated_row

                if validated_bindings is not None:
                    await conn.execute(
                        "DELETE FROM ai_agent_models WHERE agent_id = $1", agent_uuid
                    )
                    if validated_bindings:
                        await conn.executemany(
                            """
                            INSERT INTO ai_agent_models (
                                agent_id, provider_id, is_default, created_at, created_by
                            )
                            VALUES ($1, $2, $3, NOW(), $4)
                            """,
                            [
                                (agent_uuid, pu, is_def, op_uuid)
                                for pu, is_def in validated_bindings
                            ],
                        )

                if validated_tools is not None:
                    await conn.execute(
                        "DELETE FROM ai_agent_mcp WHERE agent_id = $1", agent_uuid
                    )
                    if validated_tools:
                        await conn.executemany(
                            """
                            INSERT INTO ai_agent_mcp (
                                agent_id, mcp_id, created_at, created_by
                            )
                            VALUES ($1, $2, NOW(), $3)
                            """,
                            [(agent_uuid, tu, op_uuid) for tu in validated_tools],
                        )

            aid_str = str(agent_uuid)
            models_map = await self._fetch_bound_models_by_agent_ids(conn, [agent_uuid])
            tools_map = await self._fetch_bound_tools_by_agent_ids(conn, [agent_uuid])
            return self._format_admin_agent_row(
                dict(latest_row),
                models_map.get(aid_str, []),
                tools_map.get(aid_str, []),
            )

    async def update_agent_models(
        self,
        agent_id: str,
        models: List[Dict[str, Any]],
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """独立全量同步指定智能体的模型关联与各模型类别默认主模型标记 (ai_agent_models)"""
        return await self.update_agent(
            agent_id=agent_id,
            model_bindings=models,
            operator_id=operator_id,
        )

    async def update_agent_tools(
        self,
        agent_id: str,
        tool_ids: List[str],
        operator_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """独立全量同步指定智能体挂载的 MCP 工具列表 (ai_agent_mcp)"""
        return await self.update_agent(
            agent_id=agent_id,
            tool_ids=tool_ids,
            operator_id=operator_id,
        )

    async def delete_agent(self, agent_id: str) -> bool:
        """删除智能体。若有已绑定硬件设备关联、属于默认智能体或存在近期活跃会话，则抛出 ValueError 阻止删除。"""
        agent_uuid = self.parse_optional_uuid(agent_id)
        if agent_uuid is None:
            return False
        async with self.acquire() as conn:
            target = await conn.fetchrow(
                "SELECT id, agent_code, name FROM ai_agents WHERE id = $1", agent_uuid
            )
            if not target:
                return False

            agent_code = target["agent_code"]
            agent_name = target["name"] or agent_code

            used_devices = await conn.fetch(
                "SELECT device_id FROM dev_devices WHERE agent_id = $1 AND is_bound = TRUE",
                agent_uuid,
            )
            if used_devices:
                dev_ids = [d["device_id"] for d in used_devices]
                dev_preview = ", ".join(dev_ids[:3]) + (
                    "..." if len(dev_ids) > 3 else ""
                )
                raise ValueError(
                    f"无法删除智能体 [{agent_name}]: 正在被 {len(used_devices)} 台硬件设备绑定使用中 ({dev_preview})，请先解绑或迁移设备关联。"
                )

            default_setting = await conn.fetchval(
                "SELECT value FROM sys_settings WHERE key = 'device.default_agent_code' AND is_active = TRUE"
            )
            decoded_default = (
                str(self.decode_json_value(default_setting) or "").strip()
                if default_setting is not None
                else ""
            )
            if decoded_default == agent_code:
                raise ValueError(
                    f"无法删除智能体 [{agent_name}]: 当前智能体已被配置为系统全局默认智能体 (device.default_agent_code)，禁止删除。"
                )

            active_count = int(
                await conn.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM ai_chat_sessions
                    WHERE agent_id = $1
                      AND status = 'active'
                      AND last_message_at >= NOW() - INTERVAL '30 minutes'
                    """,
                    agent_uuid,
                )
                or 0
            )
            if active_count > 0:
                raise ValueError(
                    f"无法删除智能体 [{agent_name}]: 当前仍有 {active_count} 个活跃未关闭的对话会话正在使用该智能体，请稍后再试。"
                )

            await conn.execute(
                "UPDATE dev_devices SET agent_id = NULL WHERE agent_id = $1 AND is_bound = FALSE",
                agent_uuid,
            )
            res = await conn.execute("DELETE FROM ai_agents WHERE id = $1", agent_uuid)
            return "DELETE 1" in res

    async def get_agent_tools(
        self, agent_id: str, enabled_only: bool = True
    ) -> List[Dict[str, Any]]:
        """通过 ai_agent_mcp 多对多映射表联表拉取智能体挂载的 MCP 工具运行时配置"""
        agent_uuid = self.parse_optional_uuid(agent_id)
        if agent_uuid is None:
            return []
        active_clause = " AND m.is_active = TRUE" if enabled_only else ""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT
                    m.id::text AS tool_id,
                    m.name,
                    m.transport,
                    m.endpoint_url,
                    m.auth_token,
                    m.config_payload,
                    m.is_active
                FROM ai_agent_mcp amcp
                JOIN ai_mcp m ON amcp.mcp_id = m.id
                WHERE amcp.agent_id = $1{active_clause}
                ORDER BY m.name ASC, amcp.id ASC
                """,
                agent_uuid,
            )
            results: List[Dict[str, Any]] = []
            for r in rows:
                runtime_cfg = _build_mcp_runtime_config(
                    transport=str(r["transport"]),
                    endpoint_url=str(r["endpoint_url"] or ""),
                    auth_token=str(r["auth_token"] or ""),
                    config_payload=BaseRepository.ensure_json_dict(r["config_payload"]),
                )
                results.append(
                    {
                        "tool_id": str(r["tool_id"]),
                        "tool_type": "mcp",
                        "tool_name": str(r["name"]),
                        "transport": str(r["transport"]),
                        "endpoint_url": str(r["endpoint_url"] or ""),
                        "is_enabled": bool(r["is_active"]),
                        "config_payload": runtime_cfg,
                    }
                )
            return results

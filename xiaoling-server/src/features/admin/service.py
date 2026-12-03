from __future__ import annotations

import inspect
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import casbin
from fastapi import FastAPI

from config.logger import get_logger
from core.utils.uuid_util import uuid7_str
from features.admin.repository import AdminRepository
from features.user.repository import UserRepository

logger = get_logger(__name__)

CONTROLLED_PREFIXES = ("/adm", "/usr")
_UNCONTROLLED_ROUTE_KEYS: Set[Tuple[str, str]] = {("/usr/logout", "POST")}
_ROLE_CODE_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{1,31}$")
_OPENAPI_PATH_PARAM_RE = re.compile(r"\{([^}:]+)(?::[^}]+)?\}")


def _validate_role_code_format(role_code: str) -> str:
    """严格校验角色编码格式，禁含逗号、空白或控制字符以防破坏 Casbin 策略规则 (SEC-01)"""
    clean = (role_code or "").strip()
    if not clean:
        raise ValueError("角色编码 (role_code) 不能为空")
    if not _ROLE_CODE_RE.match(clean):
        raise ValueError(
            f"角色编码 [{clean}] 格式非法：仅允许字母开头，由字母、数字、下划线或短横线组成 (2~32位)"
        )
    return clean


def normalize_endpoint_path(path: str) -> str:
    """将 FastAPI 路径参数转换为 Casbin keyMatch2 单段占位符 (如 /adm/roles/{role_code} -> /adm/roles/:role_code)"""
    return _OPENAPI_PATH_PARAM_RE.sub(r":\1", path)


def extract_controlled_endpoints(app: FastAPI) -> List[Dict[str, Any]]:
    """从 FastAPI 实例提取全部受 RBAC 管控的 HTTP 端点清单"""
    endpoints_to_sync: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, str]] = set()
    prefix_tags: Dict[str, str] = {
        "/adm": "管理后台",
        "/usr": "用户中心",
    }

    openapi = app.openapi()
    for path, methods in openapi.get("paths", {}).items():
        if not any(path.startswith(prefix) for prefix in CONTROLLED_PREFIXES):
            continue

        parts = [p for p in path.split("/") if p]
        prefix_root = f"/{parts[0]}" if parts else ""
        normalized_path = normalize_endpoint_path(path)

        for method, spec in methods.items():
            action = method.upper()[:10]
            if action not in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                continue
            if spec.get("deprecated") is True:
                continue

            key = (normalized_path, action)
            if key in _UNCONTROLLED_ROUTE_KEYS:
                continue

            summary = str(spec.get("summary") or spec.get("operationId") or "")[:50]
            description = str(spec.get("description") or "")[:255]
            tags = spec.get("tags", [])
            if tags and prefix_root and prefix_root not in prefix_tags:
                prefix_tags[prefix_root] = tags[0]

            if key not in seen_keys:
                seen_keys.add(key)
                endpoints_to_sync.append(
                    {
                        "id": uuid7_str(),
                        "endpoint": normalized_path,
                        "action": action,
                        "summary": summary,
                        "description": description,
                    }
                )

    for prefix_root, tag in prefix_tags.items():
        wildcard_path = f"{prefix_root}/*"
        key = (wildcard_path, "*")
        if key not in seen_keys:
            seen_keys.add(key)
            endpoints_to_sync.append(
                {
                    "id": uuid7_str(),
                    "endpoint": wildcard_path,
                    "action": "*",
                    "summary": f"{tag} (全部权限)",
                    "description": f"拥有 {prefix_root} 模块下所有接口的完整操作权限",
                }
            )

    return endpoints_to_sync


class AdminService:
    """管理后台角色与 Casbin 权限治理服务（纯构造器依赖注入，增量策略持久化）"""

    def __init__(
        self,
        repo: AdminRepository,
        user_repo: UserRepository,
        enforcer: casbin.AsyncEnforcer,
    ):
        self.repo = repo
        self.user_repo = user_repo
        self.enforcer = enforcer

    async def sync_api_endpoints(self, app: FastAPI) -> int:
        endpoints = extract_controlled_endpoints(app)
        res = await self.repo.upsert_endpoints(endpoints)
        count, rules_mutated = res if isinstance(res, tuple) else (int(res), False)
        if rules_mutated:
            load_fn = getattr(self.enforcer, "load_policy", None)
            if inspect.iscoroutinefunction(load_fn):
                await load_fn()
        logger.info(f"[API Sync] 成功同步 {count} 个受控 API 端点至 sys_api_endpoints 表")
        return count

    async def init_default_admin_rules(self) -> None:
        await self.repo.ensure_builtin_roles()

        if not self.enforcer.has_policy("admin", "/*", "*"):
            await self.enforcer.add_policy("admin", "/*", "*")

        if not self.enforcer.has_policy("user", "/usr/*", "*"):
            await self.enforcer.add_policy("user", "/usr/*", "*")

    async def list_api_endpoints(self, page: int = 1, size: int = 200) -> Dict[str, Any]:
        total, items = await self.repo.list_endpoints_paged(page=page, size=size)
        return {"items": items, "total": total, "page": page, "size": size}

    async def list_roles(
        self, page: int = 1, size: int = 20, search: Optional[str] = None
    ) -> Dict[str, Any]:
        endpoints = await self.repo.list_endpoints()
        endpoint_map: Dict[Tuple[str, str], Dict[str, str]] = {
            (ep["endpoint"], ep["action"]): {"id": ep["id"], "summary": ep["summary"]}
            for ep in endpoints
        }

        grouped_perms: Dict[str, List[Dict[str, Any]]] = {}
        for policy in self.enforcer.get_policy():
            if len(policy) >= 3:
                role_name, resource, action = policy[0], policy[1], policy[2]
                ep_meta = endpoint_map.get((resource, action), {"id": "", "summary": ""})
                summary_text = ep_meta["summary"]
                if not summary_text and (resource, action) == ("/*", "*"):
                    summary_text = "全系统最高权限 (超级管理员内置通配)"
                grouped_perms.setdefault(role_name, []).append(
                    {
                        "id": ep_meta["id"],
                        "resource": resource,
                        "action": action,
                        "summary": summary_text,
                    }
                )

        grouped_users: Dict[str, set] = {}
        for gp in self.enforcer.get_grouping_policy():
            if len(gp) >= 2:
                grouped_users.setdefault(gp[1], set()).add(gp[0])

        total, rows = await self.repo.list_roles_paged(
            page=page, size=size, search=search
        )
        items = [
            {
                "role_code": r["role_code"],
                "role_name": r["role_name"],
                "description": r["description"] or "",
                "is_system": bool(r["is_system"]),
                "permissions": grouped_perms.get(r["role_code"], []),
                "user_count": len(grouped_users.get(r["role_code"], set())),
                "updated_at": r["updated_at"].isoformat() if r.get("updated_at") else None,
            }
            for r in rows
        ]
        return {"items": items, "page": page, "size": size, "total": total}

    async def get_role_names(self) -> List[Dict[str, Any]]:
        return await self.repo.list_role_names()

    async def create_role(
        self,
        role_code: str,
        role_name: str,
        description: str = "",
        endpoint_ids: Optional[List[str]] = None,
        operator_id: Optional[str] = None,
    ) -> None:
        code_clean = _validate_role_code_format(role_code)
        name_clean = (role_name or "").strip()
        if not name_clean:
            raise ValueError("角色中文名称 (role_name) 不能为空")

        if await self.repo.get_role(code_clean):
            raise ValueError(f"角色编码 [{code_clean}] 已存在")

        await self.repo.insert_role(
            code_clean, name_clean, description or "", operator_id=operator_id
        )

        if endpoint_ids:
            endpoints = await self.repo.get_endpoints_by_ids(endpoint_ids)
            rules = [
                [code_clean, ep["endpoint"], ep["action"]]
                for ep in endpoints
                if not self.enforcer.has_policy(code_clean, ep["endpoint"], ep["action"])
            ]
            if rules:
                add_batch = getattr(self.enforcer, "add_policies", None)
                if callable(add_batch):
                    await add_batch(rules)
                else:
                    for r in rules:
                        await self.enforcer.add_policy(*r)

    async def update_role(
        self,
        role_code: str,
        role_name: Optional[str] = None,
        description: Optional[str] = None,
        endpoint_ids: Optional[List[str]] = None,
        operator_id: Optional[str] = None,
    ) -> None:
        code_clean = _validate_role_code_format(role_code)
        existing_role = await self.repo.get_role(code_clean)
        if not existing_role:
            raise ValueError(f"角色 [{code_clean}] 不存在")

        is_sys = bool(existing_role.get("is_system"))
        if is_sys and endpoint_ids is not None:
            if code_clean == "admin":
                raise ValueError(
                    "系统内置超级管理员角色 [admin] 拥有全系统最高权限，禁止修改或清空其权限策略"
                )
            if len(endpoint_ids) == 0:
                raise ValueError(f"系统内置核心角色 [{code_clean}] 禁止清空全部权限策略")

        await self.repo.update_role_metadata(
            code_clean,
            role_name=role_name,
            description=description,
            operator_id=operator_id,
        )

        if endpoint_ids is not None:
            endpoints = await self.repo.get_endpoints_by_ids(endpoint_ids)
            if is_sys and not endpoints:
                raise ValueError(
                    f"系统内置核心角色 [{code_clean}] 至少需要保留一条有效权限策略"
                )
            await self.enforcer.remove_filtered_policy(0, code_clean)
            rules = [
                [code_clean, ep["endpoint"], ep["action"]]
                for ep in endpoints
                if not self.enforcer.has_policy(code_clean, ep["endpoint"], ep["action"])
            ]
            if rules:
                add_batch = getattr(self.enforcer, "add_policies", None)
                if callable(add_batch):
                    await add_batch(rules)
                else:
                    for r in rules:
                        await self.enforcer.add_policy(*r)

    async def _get_role_subject_ids(self, role_code: str) -> List[str]:
        """兼容同步/异步 Casbin Enforcer 读取指定角色关联的主体 ID 列表"""
        fn = getattr(self.enforcer, "get_users_for_role", None)
        if callable(fn):
            raw = fn(role_code)
            if inspect.isawaitable(raw):
                raw = await raw
            if isinstance(raw, (list, tuple, set)):
                return list(dict.fromkeys(str(s) for s in raw if s))
        return list(
            dict.fromkeys(
                str(gp[0])
                for gp in self.enforcer.get_grouping_policy()
                if len(gp) >= 2 and gp[1] == role_code and gp[0]
            )
        )

    async def delete_role(self, role_code: str) -> None:
        code_clean = (role_code or "").strip()
        existing = await self.repo.get_role(code_clean)
        if not existing:
            raise ValueError(f"角色 [{code_clean}] 不存在")
        if existing["is_system"]:
            raise ValueError(f"系统内置核心角色 [{code_clean}] 禁止删除")

        users = await self._get_role_subject_ids(code_clean)
        if users:
            raise ValueError(
                f"角色 [{code_clean}] 仍有 {len(users)} 位用户关联绑定中，禁止删除，请先解除用户角色关联。"
            )

        await self.repo.delete_role(code_clean)
        await self.enforcer.remove_filtered_policy(0, code_clean)
        await self.enforcer.remove_filtered_grouping_policy(1, code_clean)

    async def list_role_users(self, role_code: str) -> Dict[str, Any]:
        """查询角色关联用户穿梭框数据（已关联用户 ID 列表 + 全部可选用户明细）"""
        code_clean = (role_code or "").strip()
        existing = await self.repo.get_role(code_clean)
        if not existing:
            raise ValueError(f"角色 [{code_clean}] 不存在")

        assigned_ids = await self._get_role_subject_ids(code_clean)

        db_users = await self.user_repo.list_assignable_users_for_role(assigned_ids)
        db_user_map = {str(u["id"]): u for u in db_users}

        all_users: List[Dict[str, Any]] = list(db_users)
        for subj in assigned_ids:
            if subj not in db_user_map:
                all_users.append(
                    {
                        "id": subj,
                        "email": subj if "@" in subj else "",
                        "status": "unknown",
                    }
                )

        return {
            "role_code": code_clean,
            "assigned_user_ids": assigned_ids,
            "users": all_users,
        }

    async def update_role_users(
        self,
        role_code: str,
        user_ids: List[str],
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """全量保存指定角色的关联用户列表（差异增删 Casbin g 规则，无全表 TRUNCATE）"""
        code_clean = (role_code or "").strip()
        existing = await self.repo.get_role(code_clean)
        if not existing:
            raise LookupError(f"角色 [{code_clean}] 不存在")

        target_ids = list(
            dict.fromkeys(str(u).strip() for u in (user_ids or []) if str(u).strip())
        )
        target_set = set(target_ids)

        if (
            code_clean == "admin"
            and operator_id is not None
            and str(operator_id) not in target_set
        ):
            raise ValueError("安全保护：禁止移除当前登录管理员自身的 admin 核心权限")

        current_set = set(await self._get_role_subject_ids(code_clean))

        if not target_ids:
            if current_set:
                await self.enforcer.remove_filtered_grouping_policy(1, code_clean)
        else:
            for uid in current_set - target_set:
                await self.enforcer.delete_role_for_user(uid, code_clean)
            for uid in target_ids:
                if uid not in current_set:
                    await self.enforcer.add_role_for_user(uid, code_clean)

        return {"role_code": code_clean, "user_count": len(target_ids)}

    async def list_users(
        self,
        page: int = 1,
        size: int = 20,
        search: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Dict[str, Any]:
        """分页查询系统用户列表并聚合其名下 Casbin 角色"""
        total, raw_users = await self.user_repo.list_users_paged(
            page=page, size=size, search=search, status=status
        )
        users = []
        for u in raw_users:
            email = u.get("email") or ""
            uid = u.get("id") or ""
            roles = await self.enforcer.get_roles_for_user(str(uid)) if uid else []
            users.append(
                {
                    "id": str(uid),
                    "email": email,
                    "status": u.get("status") or "active",
                    "roles": roles or [],
                    "created_at": (
                        u["created_at"].isoformat() if u.get("created_at") else None
                    ),
                    "last_login_at": (
                        u["last_login_at"].isoformat() if u.get("last_login_at") else None
                    ),
                }
            )
        return {"items": users, "page": page, "size": size, "total": total}

    async def create_user(
        self,
        email: str,
        password: str,
        roles: Optional[List[str]] = None,
        status: str = "active",
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Admin 后台创建新用户并同步赋予初始角色"""
        from features.user.strategies.password import hash_password_async

        clean_email = email.strip().lower()
        if not clean_email or "@" not in clean_email:
            raise ValueError("请输入合法的邮箱格式")
        if not password or len(password) < 6:
            raise ValueError("密码长度至少为 6 位")

        raw_roles = roles if roles else ["user"]
        validated_roles = [_validate_role_code_format(r) for r in raw_roles if r and r.strip()]

        existing = await self.user_repo.get_user_by_email(clean_email)
        if existing:
            raise ValueError(f"邮箱账号 [{clean_email}] 已存在")

        clean_status = status.strip().lower() if status else "active"
        if clean_status not in ("active", "disabled"):
            raise ValueError("status 仅支持 'active' 或 'disabled'")

        pwd_hash = await hash_password_async(password)
        new_user = await self.user_repo.create_user(
            clean_email,
            password_hash=pwd_hash,
            status=clean_status,
            operator_id=operator_id,
        )
        uid_str = str(new_user["id"])

        for r_clean in validated_roles:
            await self.enforcer.add_role_for_user(uid_str, r_clean)

        created_at = new_user.get("created_at")
        last_login = new_user.get("last_login_at")
        return {
            "id": uid_str,
            "email": clean_email,
            "status": new_user.get("status", clean_status),
            "roles": validated_roles,
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
            "last_login_at": last_login.isoformat() if hasattr(last_login, "isoformat") else last_login,
        }

    async def update_user(
        self,
        user_id: str,
        status: Optional[str] = None,
        roles: Optional[List[str]] = None,
        password: Optional[str] = None,
        operator_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Admin 后台修改用户状态、角色或重设密码（含管理员自我禁用/自我降权防锁死保护 SEC-01）"""
        from features.user.strategies.password import hash_password_async

        target = await self.user_repo.get_user_by_id(user_id)
        if not target:
            raise ValueError(f"未找到目标用户 [{user_id}]")

        uid_str = str(target["id"])
        is_self_edit = bool(operator_id and str(operator_id).strip() == uid_str)

        clean_status: Optional[str] = None
        if status is not None:
            clean_status = status.strip().lower()
            if clean_status not in ("active", "disabled"):
                raise ValueError("status 仅支持 'active' 或 'disabled'")
            if is_self_edit and clean_status != "active":
                raise ValueError("禁止禁用当前登录管理员自身账号")

        validated_roles: Optional[List[str]] = None
        if roles is not None:
            validated_roles = [_validate_role_code_format(r) for r in roles if r and r.strip()]
            if is_self_edit and "admin" not in validated_roles:
                raise ValueError("禁止移除当前登录管理员自身的 admin 角色权限")

        has_new_pwd = bool(password and password.strip())
        if has_new_pwd and len(password.strip()) < 6:
            raise ValueError("密码长度至少为 6 位")
        pwd_hash = await hash_password_async(password) if has_new_pwd else None
        updated_row = await self.user_repo.update_user_status_or_password(
            user_id=user_id,
            status=clean_status,
            password_hash=pwd_hash,
            operator_id=operator_id,
        )
        if clean_status == "disabled" or has_new_pwd:
            revoke_fn = getattr(self.user_repo, "revoke_all_user_tokens", None)
            if callable(revoke_fn):
                await revoke_fn(uid_str)

        email = (target.get("email") or "").strip().lower()
        if validated_roles is not None:
            await self.enforcer.delete_roles_for_user(uid_str)
            for role_clean in validated_roles:
                await self.enforcer.add_role_for_user(uid_str, role_clean)

        user_roles = await self.enforcer.get_roles_for_user(uid_str)
        created_at = target.get("created_at")
        last_login = target.get("last_login_at")
        return {
            "id": user_id,
            "email": email,
            "status": updated_row.get("status") if updated_row else target.get("status"),
            "roles": user_roles,
            "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
            "last_login_at": last_login.isoformat() if hasattr(last_login, "isoformat") else last_login,
        }

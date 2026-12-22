# -*- coding: utf-8 -*-
"""外贸工作台 v7.0 可扩展模块注册框架。

为后续不断新增的外贸业务能力（行业新闻、自动报价、公式配置、版型库、装箱等）
提供统一的模块注册、数据库建表、权限声明、审计映射与请求分发中心。
核心目标：新增独立业务模块时无需在 app.py 中反复堆叠路由与散落建表。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple


@dataclass
class ModuleSpec:
    """单个可扩展业务模块的元数据与钩子声明。"""
    id: str
    name: str
    version: str
    prefix: str
    description: str = ""
    ensure_schema: Optional[Callable] = None
    handle_get: Optional[Callable] = None
    handle_post: Optional[Callable] = None
    nolock_get: Optional[Dict[str, Callable]] = None
    nolock_post: Optional[Dict[str, Callable]] = None
    role_rules: Optional[Dict[str, str]] = None   # "METHOD /api/..." -> "admin" | "manager" | "sales"
    audit_names: Optional[Dict[str, str]] = None  # "/api/..." -> 操作中文名
    sub_entries: List[Dict[str, str]] = field(default_factory=list)
    enabled: bool = True


class ModuleRegistry:
    """工作台模块注册中心（单例）。"""

    def __init__(self):
        self._modules: Dict[str, ModuleSpec] = {}
        self._builtins_loaded = False

    def register(self, spec: ModuleSpec) -> ModuleSpec:
        self._modules[spec.id] = spec
        self._sync_account_rules(spec)
        return spec

    @staticmethod
    def _sync_account_rules(spec: ModuleSpec) -> None:
        try:
            import accounts
            for route_key, role in (spec.role_rules or {}).items():
                if role == "admin":
                    accounts.ADMIN_EXACT.add(route_key)
                elif role == "manager":
                    accounts.MANAGER_EXACT.add(route_key)
            for path, label in (spec.audit_names or {}).items():
                accounts.AUDIT_NAMES[path] = label
        except Exception:
            pass

    def all_specs(self) -> List[ModuleSpec]:
        return list(self._modules.values())

    def ensure_all(self, conn) -> None:
        """在 core.init_db() 末尾按注册顺序初始化所有模块的 SQLite 表与预置数据。"""
        for spec in self._modules.values():
            if not spec.enabled or not spec.ensure_schema:
                continue
            spec.ensure_schema(conn)

    def match(self, path: str) -> Optional[ModuleSpec]:
        for spec in self._modules.values():
            if spec.enabled and spec.prefix and path.startswith(spec.prefix):
                return spec
        return None

    def dispatch_get(self, path: str, query: dict, locked_db) -> Tuple[bool, Optional[dict]]:
        """返回 (handled, result)。handled=False 表示没有模块认领此路径。"""
        spec = self.match(path)
        if not spec:
            return False, None
        if spec.nolock_get and path in spec.nolock_get:
            return True, spec.nolock_get[path](locked_db, query)
        if spec.handle_get:
            with locked_db() as c:
                r = spec.handle_get(c, path, query)
            if r is not None:
                return True, r
        return False, None

    def dispatch_post(self, path: str, body: dict, locked_db, user=None) -> Tuple[bool, Optional[dict]]:
        """返回 (handled, result)。"""
        spec = self.match(path)
        if not spec:
            return False, None
        if spec.nolock_post and path in spec.nolock_post:
            return True, spec.nolock_post[path](locked_db, body)
        if spec.handle_post:
            with locked_db() as c:
                r = spec.handle_post(c, path, body, user=user)
            if r is not None:
                return True, r
        return False, None

    def manifest(self, role: str = "admin") -> dict:
        try:
            import accounts
            rank = accounts.RANK.get(role, 1)
        except Exception:
            rank = 3
        items = []
        for s in self._modules.values():
            items.append({
                "id": s.id,
                "name": s.name,
                "version": s.version,
                "prefix": s.prefix,
                "description": s.description,
                "enabled": s.enabled,
                "accessible": rank >= 1,
                "sub_entries": s.sub_entries,
            })
        return {
            "ok": True,
            "version": "7.0.0",
            "modules": items,
        }


REGISTRY = ModuleRegistry()


def ensure_all(conn) -> None:
    REGISTRY.ensure_all(conn)


def register_builtins() -> None:
    """惰性注册全部内置业务模块，避免循环导入。"""
    if REGISTRY._builtins_loaded:
        return
    REGISTRY._builtins_loaded = True
    import news_hub
    import quotation
    import packing

    for mod in (news_hub, quotation, packing):
        spec = mod.get_module_spec()
        REGISTRY.register(spec)

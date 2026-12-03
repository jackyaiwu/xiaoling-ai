"""自动扫描并加载 core.ai.tools.functions 下的内置工具函数模块"""

import importlib
import pkgutil

_INFRA_MODULES = frozenset({"executor", "loader"})


def auto_import_functions(package_name: str = "core.ai.tools.functions") -> None:
    """自动导入指定函数包内的所有业务函数模块（跳过基础设施模块）"""
    package = importlib.import_module(package_name)
    for _, module_name, _ in pkgutil.iter_modules(package.__path__):
        if module_name in _INFRA_MODULES or module_name.startswith("_"):
            continue
        importlib.import_module(f"{package_name}.{module_name}")

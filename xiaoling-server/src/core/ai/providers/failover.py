from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Mapping, Optional, Sequence, TypeVar

from config.logger import get_logger
from core.ai.providers.spec import ProviderSpec

logger = get_logger(__name__)

R = TypeVar("R")
P = TypeVar("P")


async def run_async_with_failover(
    candidates: Sequence[ProviderSpec | Mapping[str, Any]],
    factory_fn: Callable[[ProviderSpec | Mapping[str, Any]], P],
    call_fn: Callable[[P, ProviderSpec], Awaitable[R]],
    *,
    task_name: str = "AI",
    close_after_call: bool = True,
) -> R:
    """
    通用异步主备自动故障切换执行器（对齐 VoiceAI model_candidates 容灾机制）：
    按候选列表顺序（is_default=True 主模型优先，其余为备选）依次尝试；
    主模型抛出异常或返回空值时自动降级至下一个备选模型。
    """
    if not candidates:
        raise ValueError(f"[{task_name}] 未提供任何可用的模型候选配置")

    total = len(candidates)
    last_exc: Optional[Exception] = None

    for idx, raw_cand in enumerate(candidates):
        spec = (
            raw_cand
            if isinstance(raw_cand, ProviderSpec)
            else ProviderSpec.from_dict(raw_cand)
        )
        label = spec.name or spec.model_name or spec.brand_name or f"candidate-{idx + 1}"
        if idx > 0:
            logger.warning(
                f"[{task_name}] 主模型/前序模型异常，自动切换备选模型 ({idx + 1}/{total}): "
                f"provider={label}, model={spec.model_name}"
            )

        provider: Optional[P] = None
        try:
            provider = factory_fn(spec)
            return await call_fn(provider, spec)
        except Exception as err:
            last_exc = err
            if idx + 1 < total:
                logger.warning(
                    f"[{task_name}] 模型 [{label}] 调用失败，准备尝试下一备选: {err}"
                )
            else:
                logger.error(
                    f"[{task_name}] 全部 {total} 个候选模型均调用失败: {err}",
                    exc_info=True,
                )
        finally:
            if close_after_call and provider is not None and hasattr(provider, "close"):
                try:
                    maybe_coro = provider.close()  # type: ignore[attr-defined]
                    if hasattr(maybe_coro, "__await__"):
                        await maybe_coro
                except Exception:
                    pass

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"[{task_name}] 所有候选模型调用失败")

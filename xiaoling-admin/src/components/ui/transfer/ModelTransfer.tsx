import React, { useCallback, useMemo } from "react";
import Badge, { BadgeColor } from "../badge/Badge";
import {
  AgentModelBindingInput,
  ModelProviderItem,
} from "../../../services/aiService";
import { Transfer } from "./Transfer";

interface ModelTransferProps {
  allProviders: ModelProviderItem[];
  selectedModels: AgentModelBindingInput[];
  onChange: (nextModels: AgentModelBindingInput[]) => void;
  className?: string;
}

const MODEL_TYPE_COLOR: Record<string, BadgeColor> = {
  LLM: "primary",
  VLM: "primary",
  ASR: "warning",
  VAD: "warning",
  TTS: "primary",
  S2S: "success",
};

/**
 * 规范化已选模型的同类别默认标记：
 * - 同一模型类别仅选 1 个时：自动标记 is_default = true；
 * - 同一模型类别选 >= 2 个时：确保有且仅有 1 个 is_default = true；
 * - 按模型类别聚合排序，方便直观对比同类主备模型与硬件默认生效模型。
 */
export function normalizeModelSelections(
  items: AgentModelBindingInput[],
  providerMap: Map<string, ModelProviderItem>,
): AgentModelBindingInput[] {
  const deduped: AgentModelBindingInput[] = [];
  const seen = new Set<string>();
  for (const item of items) {
    if (!item.provider_id || seen.has(item.provider_id)) continue;
    seen.add(item.provider_id);
    deduped.push({
      provider_id: item.provider_id,
      is_default: Boolean(item.is_default),
    });
  }

  const byType = new Map<string, AgentModelBindingInput[]>();
  for (const item of deduped) {
    const prov = providerMap.get(item.provider_id);
    const normType = (prov?.model_type || "other").trim().toLowerCase();
    const list = byType.get(normType) || [];
    list.push(item);
    byType.set(normType, list);
  }

  const sortedTypes = Array.from(byType.keys()).sort((a, b) =>
    a.localeCompare(b),
  );
  const result: AgentModelBindingInput[] = [];

  for (const normType of sortedTypes) {
    const group = byType.get(normType) || [];
    if (group.length === 1) {
      result.push({ provider_id: group[0].provider_id, is_default: true });
    } else if (group.length > 1) {
      let foundDefault = false;
      const normalizedGroup = group.map((g) => {
        if (g.is_default && !foundDefault) {
          foundDefault = true;
          return { provider_id: g.provider_id, is_default: true };
        }
        return { provider_id: g.provider_id, is_default: false };
      });
      if (!foundDefault) {
        normalizedGroup[0].is_default = true;
      }
      result.push(...normalizedGroup);
    }
  }

  return result;
}

export const ModelTransfer: React.FC<ModelTransferProps> = ({
  allProviders,
  selectedModels,
  onChange,
  className = "",
}) => {
  const providerMap = useMemo(() => {
    const map = new Map<string, ModelProviderItem>();
    for (const p of allProviders) {
      map.set(p.id, p);
    }
    return map;
  }, [allProviders]);

  const bindingMap = useMemo(() => {
    const map = new Map<string, AgentModelBindingInput>();
    for (const m of selectedModels) {
      map.set(m.provider_id, m);
    }
    return map;
  }, [selectedModels]);

  const availableProviders = useMemo(() => {
    return allProviders
      .filter((p) => p.is_active && !bindingMap.has(p.id))
      .sort((a, b) => {
        const typeCmp = (a.model_type || "").localeCompare(b.model_type || "");
        if (typeCmp !== 0) return typeCmp;
        return (a.name || "").localeCompare(b.name || "");
      });
  }, [allProviders, bindingMap]);

  const selectedProviders = useMemo(() => {
    return selectedModels
      .map((m) => providerMap.get(m.provider_id))
      .filter((p): p is ModelProviderItem => Boolean(p));
  }, [selectedModels, providerMap]);

  const typeCountMap = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of selectedProviders) {
      const key = (p.model_type || "").trim().toLowerCase();
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    return counts;
  }, [selectedProviders]);

  const emitNormalized = useCallback(
    (rawNext: AgentModelBindingInput[]) => {
      onChange(normalizeModelSelections(rawNext, providerMap));
    },
    [onChange, providerMap],
  );

  const handleKeysChange = useCallback(
    (nextIds: string[]) => {
      const rawNext: AgentModelBindingInput[] = nextIds.map((id) => ({
        provider_id: id,
        is_default: bindingMap.get(id)?.is_default ?? false,
      }));
      emitNormalized(rawNext);
    },
    [bindingMap, emitNormalized],
  );

  const handleSetDefault = useCallback(
    (providerId: string) => {
      const targetProv = providerMap.get(providerId);
      if (!targetProv) return;
      const targetType = (targetProv.model_type || "").trim().toLowerCase();
      const updated = selectedModels.map((m) => {
        const p = providerMap.get(m.provider_id);
        const mType = (p?.model_type || "").trim().toLowerCase();
        if (mType !== targetType) return m;
        return {
          provider_id: m.provider_id,
          is_default: m.provider_id === providerId,
        };
      });
      emitNormalized(updated);
    },
    [providerMap, selectedModels, emitNormalized],
  );

  const getKey = useCallback((p: ModelProviderItem) => p.id, []);

  const filterOption = useCallback((p: ModelProviderItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    const modeLabel = p.is_local ? "本地 local" : "云端 cloud";
    return (
      (p.name || "").toLowerCase().includes(kw) ||
      (p.model_type || "").toLowerCase().includes(kw) ||
      (p.brand_name || "").toLowerCase().includes(kw) ||
      (p.model_name || "").toLowerCase().includes(kw) ||
      modeLabel.includes(kw)
    );
  }, []);

  const renderItem = useCallback(
    (p: ModelProviderItem, side: "left" | "right") => {
      const upper = (p.model_type || "").trim().toUpperCase() || "MODEL";
      const badgeColor = MODEL_TYPE_COLOR[upper] || "primary";
      return (
        <div className="flex items-center gap-1.5 min-w-0">
          <Badge size="sm" color={badgeColor}>
            {upper}
          </Badge>
          <Badge size="sm" color={p.is_local ? "light" : "primary"}>
            {p.is_local ? "本地" : "云端"}
          </Badge>
          <span className="text-[13px] font-medium text-gray-900 dark:text-white truncate">
            {p.name}
          </span>
          {side === "right" && !p.is_active && (
            <Badge size="sm" color="light">
              停用
            </Badge>
          )}
        </div>
      );
    },
    [],
  );

  const renderRightExtra = useCallback(
    (p: ModelProviderItem) => {
      const binding = bindingMap.get(p.id);
      const normType = (p.model_type || "").trim().toLowerCase();
      const sameTypeCount = typeCountMap.get(normType) || 0;

      if (binding?.is_default) {
        return (
          <Badge size="sm" color="success">
            默认
          </Badge>
        );
      }
      if (sameTypeCount >= 2) {
        return (
          <button
            type="button"
            onClick={() => handleSetDefault(p.id)}
            title="设为该类别的首选默认模型"
            className="px-2 py-0.5 rounded-full text-[11px] font-medium text-brand-600 bg-brand-50 hover:bg-brand-100 dark:bg-brand-500/15 dark:text-brand-400 dark:hover:bg-brand-500/25 transition cursor-pointer"
          >
            设为默认
          </button>
        );
      }
      return null;
    },
    [bindingMap, typeCountMap, handleSetDefault],
  );

  return (
    <Transfer
      availableItems={availableProviders}
      selectedItems={selectedProviders}
      getKey={getKey}
      filterOption={filterOption}
      onChange={handleKeysChange}
      renderItem={renderItem}
      renderRightExtra={renderRightExtra}
      leftTitle="待分配模型"
      rightTitle="已关联模型"
      leftPlaceholder="搜索待分配模型..."
      rightPlaceholder="搜索已关联模型..."
      leftEmptyText="所有可用模型均已关联"
      leftSearchEmptyText="未找到匹配的待选模型"
      rightEmptyText="暂未关联任何模型"
      rightSearchEmptyText="未找到匹配的已关联模型"
      moveRightTitle="移入已关联"
      removeSingleTitle="移除该模型"
      className={className}
    />
  );
};

export default ModelTransfer;

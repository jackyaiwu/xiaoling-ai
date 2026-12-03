import React, { useCallback, useMemo } from "react";
import Badge from "../badge/Badge";
import { McpToolItem } from "../../../services/aiService";
import { Transfer } from "./Transfer";

interface McpToolTransferProps {
  allTools: McpToolItem[];
  selectedToolIds: string[];
  onChange: (nextToolIds: string[]) => void;
  className?: string;
}

export const McpToolTransfer: React.FC<McpToolTransferProps> = ({
  allTools,
  selectedToolIds,
  onChange,
  className = "",
}) => {
  const toolMap = useMemo(() => {
    const map = new Map<string, McpToolItem>();
    for (const t of allTools) {
      map.set(t.id, t);
    }
    return map;
  }, [allTools]);

  const selectedSet = useMemo(
    () => new Set<string>(selectedToolIds),
    [selectedToolIds],
  );

  const availableTools = useMemo(() => {
    return allTools
      .filter((t) => t.is_active && !selectedSet.has(t.id))
      .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  }, [allTools, selectedSet]);

  const selectedTools = useMemo(() => {
    return selectedToolIds
      .map((id) => toolMap.get(id))
      .filter((t): t is McpToolItem => Boolean(t));
  }, [selectedToolIds, toolMap]);

  const getKey = useCallback((t: McpToolItem) => t.id, []);

  const filterOption = useCallback((t: McpToolItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    const cmd =
      typeof t.config_payload?.command === "string"
        ? t.config_payload.command
        : "";
    return (
      (t.name || "").toLowerCase().includes(kw) ||
      (t.transport || "").toLowerCase().includes(kw) ||
      (t.endpoint_url || "").toLowerCase().includes(kw) ||
      cmd.toLowerCase().includes(kw)
    );
  }, []);

  const renderItem = useCallback((t: McpToolItem, side: "left" | "right") => {
    return (
      <div className="flex items-center gap-1.5 min-w-0">
        <span className="text-[13px] font-medium text-gray-900 dark:text-white truncate">
          {t.name}
        </span>
        {side === "right" && !t.is_active && (
          <Badge size="sm" color="light">
            停用
          </Badge>
        )}
      </div>
    );
  }, []);

  return (
    <Transfer
      availableItems={availableTools}
      selectedItems={selectedTools}
      getKey={getKey}
      filterOption={filterOption}
      onChange={onChange}
      renderItem={renderItem}
      leftTitle="可选 MCP 工具库"
      rightTitle="已关联 MCP 工具"
      leftPlaceholder="搜索工具..."
      rightPlaceholder="搜索已关联工具..."
      leftEmptyText="所有可用 MCP 工具均已关联"
      leftSearchEmptyText="未找到匹配的待选 MCP 工具"
      rightEmptyText="暂未挂载任何 MCP 外部工具"
      rightSearchEmptyText="未找到匹配的已关联 MCP 工具"
      moveRightTitle="移入已关联"
      removeSingleTitle="移除该工具"
      className={className}
    />
  );
};

export default McpToolTransfer;

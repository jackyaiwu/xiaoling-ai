import React, { useCallback, useMemo } from "react";
import Badge from "../badge/Badge";
import { AgentItem } from "../../../services/aiService";
import { Transfer } from "./Transfer";

interface AgentTransferProps {
  allAgents: AgentItem[];
  selectedAgentIds: string[];
  onChange: (nextAgentIds: string[]) => void;
  className?: string;
}

export const AgentTransfer: React.FC<AgentTransferProps> = ({
  allAgents,
  selectedAgentIds,
  onChange,
  className = "",
}) => {
  const agentMap = useMemo(() => {
    const map = new Map<string, AgentItem>();
    for (const a of allAgents) {
      map.set(a.id, a);
    }
    return map;
  }, [allAgents]);

  const selectedSet = useMemo(
    () => new Set<string>(selectedAgentIds),
    [selectedAgentIds],
  );

  const availableAgents = useMemo(() => {
    return allAgents
      .filter((a) => a.is_active && !selectedSet.has(a.id))
      .sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  }, [allAgents, selectedSet]);

  const selectedAgents = useMemo(() => {
    return selectedAgentIds
      .map((id) => agentMap.get(id))
      .filter((a): a is AgentItem => Boolean(a));
  }, [selectedAgentIds, agentMap]);

  const getKey = useCallback((a: AgentItem) => a.id, []);

  const filterOption = useCallback((a: AgentItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    return (
      (a.name || "").toLowerCase().includes(kw) ||
      (a.agent_code || "").toLowerCase().includes(kw) ||
      (a.welcome_msg || "").toLowerCase().includes(kw)
    );
  }, []);

  const renderItem = useCallback((a: AgentItem, side: "left" | "right") => {
    return (
      <div className="flex items-center gap-1.5 min-w-0">
        <span className="text-[13px] font-medium text-gray-900 dark:text-white truncate">
          {a.name}
        </span>
        {side === "right" && !a.is_active && (
          <Badge size="sm" color="light">
            停用
          </Badge>
        )}
      </div>
    );
  }, []);

  return (
    <Transfer
      availableItems={availableAgents}
      selectedItems={selectedAgents}
      getKey={getKey}
      filterOption={filterOption}
      onChange={onChange}
      renderItem={renderItem}
      leftTitle="可选智能体"
      rightTitle="已关联智能体"
      leftPlaceholder="搜索智能体..."
      rightPlaceholder="搜索已关联智能体..."
      leftEmptyText="所有启用智能体均已关联"
      leftSearchEmptyText="未找到匹配的待选智能体"
      rightEmptyText="暂未关联任何智能体"
      rightSearchEmptyText="未找到匹配的已关联智能体"
      moveRightTitle="移入已关联"
      removeSingleTitle="移除该智能体"
      className={className}
    />
  );
};

export default AgentTransfer;

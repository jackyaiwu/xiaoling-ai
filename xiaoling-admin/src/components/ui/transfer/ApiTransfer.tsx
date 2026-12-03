import React, { useCallback, useMemo } from "react";
import { ApiEndpointItem } from "../../../services/rbacService";
import { Transfer } from "./Transfer";

interface ApiTransferProps {
  allEndpoints: ApiEndpointItem[];
  selectedIds: string[];
  onChange: (selectedIds: string[]) => void;
  className?: string;
}

const METHOD_COLORS: Record<string, string> = {
  GET: "bg-blue-50 text-blue-600 border-blue-200 dark:bg-blue-950/40 dark:text-blue-400 dark:border-blue-800",
  POST: "bg-emerald-50 text-emerald-600 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-400 dark:border-emerald-800",
  PUT: "bg-amber-50 text-amber-600 border-amber-200 dark:bg-amber-950/40 dark:text-amber-400 dark:border-amber-800",
  DELETE: "bg-red-50 text-red-600 border-red-200 dark:bg-red-950/40 dark:text-red-400 dark:border-red-800",
  PATCH: "bg-purple-50 text-purple-600 border-purple-200 dark:bg-purple-950/40 dark:text-purple-400 dark:border-purple-800",
  WS: "bg-sky-50 text-sky-600 border-sky-200 dark:bg-sky-950/40 dark:text-sky-400 dark:border-sky-800",
  "*": "bg-indigo-50 text-indigo-600 border-indigo-200 dark:bg-indigo-950/40 dark:text-indigo-400 dark:border-indigo-800",
};

export const ApiTransfer: React.FC<ApiTransferProps> = ({
  allEndpoints,
  selectedIds,
  onChange,
  className = "",
}) => {
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const availableItems = useMemo(
    () => allEndpoints.filter((ep) => !selectedSet.has(ep.id)),
    [allEndpoints, selectedSet],
  );

  const selectedItems = useMemo(() => {
    const idMap = new Map(allEndpoints.map((ep) => [ep.id, ep]));
    return selectedIds
      .map((id) => idMap.get(id))
      .filter((ep): ep is ApiEndpointItem => Boolean(ep));
  }, [allEndpoints, selectedIds]);

  const getKey = useCallback((ep: ApiEndpointItem) => ep.id, []);

  const filterOption = useCallback((ep: ApiEndpointItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    return (
      ep.endpoint.toLowerCase().includes(kw) ||
      ep.action.toLowerCase().includes(kw) ||
      (ep.summary || "").toLowerCase().includes(kw) ||
      (ep.description || "").toLowerCase().includes(kw)
    );
  }, []);

  const renderItem = useCallback((ep: ApiEndpointItem) => {
    const method = ep.action.toUpperCase();
    const badgeClass =
      METHOD_COLORS[method] || "bg-gray-100 text-gray-600 border-gray-200";
    const desc = ep.summary || ep.description || "未命名接口";
    return (
      <div className="min-w-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <span
            className={`px-1.5 py-0.5 rounded text-[10.5px] font-mono font-bold border shrink-0 ${badgeClass}`}
          >
            {method}
          </span>
          <span
            className="font-mono text-[12px] font-semibold text-gray-800 dark:text-gray-200 truncate"
            title={ep.endpoint}
          >
            {ep.endpoint}
          </span>
        </div>
        <p
          className="text-[11.5px] text-gray-500 dark:text-gray-400 mt-0.5 truncate"
          title={ep.description || ep.summary || undefined}
        >
          {desc}
        </p>
      </div>
    );
  }, []);

  return (
    <Transfer
      availableItems={availableItems}
      selectedItems={selectedItems}
      getKey={getKey}
      filterOption={filterOption}
      onChange={onChange}
      renderItem={renderItem}
      leftTitle="待分配 API"
      rightTitle="已分配权限"
      leftPlaceholder="搜索待分配 API..."
      rightPlaceholder="搜索已分配 API..."
      leftEmptyText="所有 API 均已分配"
      leftSearchEmptyText="未找到匹配的待选 API"
      rightEmptyText="尚未分配任何 API 权限"
      rightSearchEmptyText="未找到匹配的已选 API"
      moveRightTitle="移入已选"
      removeSingleTitle="移除此权限"
      className={className}
    />
  );
};

export default ApiTransfer;

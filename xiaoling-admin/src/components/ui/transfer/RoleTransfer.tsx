import React, { useCallback, useMemo } from "react";
import { RoleNameItem } from "../../../services/rbacService";
import { Transfer } from "./Transfer";

interface RoleTransferProps {
  allRoles: RoleNameItem[];
  selectedCodes: string[];
  onChange: (selectedCodes: string[]) => void;
  className?: string;
}

export const RoleTransfer: React.FC<RoleTransferProps> = ({
  allRoles,
  selectedCodes,
  onChange,
  className = "",
}) => {
  const selectedSet = useMemo(() => new Set(selectedCodes), [selectedCodes]);

  const normalizedRoles = useMemo(() => {
    const map = new Map<string, RoleNameItem>();
    for (const r of allRoles) {
      map.set(r.role_code, r);
    }
    for (const code of selectedCodes) {
      if (!map.has(code)) {
        map.set(code, { role_code: code, role_name: code, is_system: false });
      }
    }
    return Array.from(map.values());
  }, [allRoles, selectedCodes]);

  const availableRoles = useMemo(
    () => normalizedRoles.filter((r) => !selectedSet.has(r.role_code)),
    [normalizedRoles, selectedSet],
  );

  const selectedRoles = useMemo(() => {
    const map = new Map(normalizedRoles.map((r) => [r.role_code, r]));
    return selectedCodes
      .map((code) => map.get(code))
      .filter((r): r is RoleNameItem => Boolean(r));
  }, [normalizedRoles, selectedCodes]);

  const getKey = useCallback((r: RoleNameItem) => r.role_code, []);

  const filterOption = useCallback((r: RoleNameItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    return (
      r.role_code.toLowerCase().includes(kw) ||
      (r.role_name || "").toLowerCase().includes(kw)
    );
  }, []);

  const renderItem = useCallback((r: RoleNameItem) => {
    return (
      <span className="block text-[13px] font-medium text-gray-900 dark:text-white truncate">
        {r.role_name || r.role_code}
      </span>
    );
  }, []);

  return (
    <Transfer
      availableItems={availableRoles}
      selectedItems={selectedRoles}
      getKey={getKey}
      filterOption={filterOption}
      onChange={onChange}
      renderItem={renderItem}
      leftTitle="待分配角色"
      rightTitle="已分配角色"
      leftPlaceholder="搜索待分配角色..."
      rightPlaceholder="搜索已分配角色..."
      leftEmptyText="所有角色均已分配"
      leftSearchEmptyText="未找到匹配的待选角色"
      rightEmptyText="暂未分配任何角色"
      rightSearchEmptyText="未找到匹配的已分配角色"
      moveRightTitle="移入已分配"
      removeSingleTitle="移除该角色"
      className={className}
    />
  );
};

export default RoleTransfer;

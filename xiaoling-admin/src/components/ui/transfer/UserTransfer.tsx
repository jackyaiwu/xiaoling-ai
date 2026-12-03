import React, { useCallback, useMemo } from "react";
import Badge from "../badge/Badge";
import { RoleAssignedUserItem } from "../../../services/rbacService";
import { Transfer } from "./Transfer";

interface UserTransferProps {
  allUsers: RoleAssignedUserItem[];
  selectedIds: string[];
  onChange: (selectedIds: string[]) => void;
  className?: string;
}

export const UserTransfer: React.FC<UserTransferProps> = ({
  allUsers,
  selectedIds,
  onChange,
  className = "",
}) => {
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const availableUsers = useMemo(
    () =>
      allUsers.filter((u) => !selectedSet.has(u.id) && u.status === "active"),
    [allUsers, selectedSet],
  );

  const selectedUsers = useMemo(() => {
    const idMap = new Map(allUsers.map((u) => [u.id, u]));
    return selectedIds
      .map((id) => idMap.get(id))
      .filter((u): u is RoleAssignedUserItem => Boolean(u));
  }, [allUsers, selectedIds]);

  const getKey = useCallback((u: RoleAssignedUserItem) => u.id, []);

  const filterOption = useCallback((u: RoleAssignedUserItem, keyword: string) => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return true;
    return (
      (u.email || "").toLowerCase().includes(kw) ||
      u.id.toLowerCase().includes(kw)
    );
  }, []);

  const renderItem = useCallback((u: RoleAssignedUserItem, side: "left" | "right") => {
    return (
      <div className="flex items-center gap-1.5 min-w-0">
        <span className="text-[13px] font-medium text-gray-800 dark:text-gray-200 truncate">
          {u.email || u.id}
        </span>
        {side === "right" && u.status !== "active" && (
          <Badge size="sm" color="light">
            停用
          </Badge>
        )}
      </div>
    );
  }, []);

  return (
    <Transfer
      availableItems={availableUsers}
      selectedItems={selectedUsers}
      getKey={getKey}
      filterOption={filterOption}
      onChange={onChange}
      renderItem={renderItem}
      leftTitle="待分配用户"
      rightTitle="已关联用户"
      leftPlaceholder="搜索待分配用户..."
      rightPlaceholder="搜索已关联用户..."
      leftEmptyText="所有用户均已关联"
      leftSearchEmptyText="未找到匹配的待选用户"
      rightEmptyText="暂未关联任何用户"
      rightSearchEmptyText="未找到匹配的已关联用户"
      moveRightTitle="移入已关联"
      removeSingleTitle="移除该用户"
      unit="人"
      className={className}
    />
  );
};

export default UserTransfer;

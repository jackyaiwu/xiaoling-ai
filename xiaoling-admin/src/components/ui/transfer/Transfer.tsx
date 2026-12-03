import React, { useMemo, useState } from "react";

export interface TransferProps<T> {
  /** 左栏待选条目（已由业务侧完成前置过滤与排序） */
  availableItems: T[];
  /** 右栏已选条目（已按业务顺序排列） */
  selectedItems: T[];
  /** 提取条目唯一键 */
  getKey: (item: T) => string;
  /** 搜索过滤函数 */
  filterOption: (item: T, keyword: string) => boolean;
  /** 选中键集合变化回调 */
  onChange: (nextSelectedKeys: string[]) => void;
  /** 渲染条目主体内容 */
  renderItem: (item: T, side: "left" | "right") => React.ReactNode;
  /** 右栏条目右侧额外操作区（位于单项移除按钮左侧） */
  renderRightExtra?: (item: T) => React.ReactNode;
  /** 左栏标题 */
  leftTitle: string;
  /** 右栏标题 */
  rightTitle: string;
  /** 左栏搜索占位文案 */
  leftPlaceholder?: string;
  /** 右栏搜索占位文案 */
  rightPlaceholder?: string;
  /** 左栏无数据文案 */
  leftEmptyText?: string;
  /** 左栏搜索无匹配文案 */
  leftSearchEmptyText?: string;
  /** 右栏无数据文案 */
  rightEmptyText?: string;
  /** 右栏搜索无匹配文案 */
  rightSearchEmptyText?: string;
  /** 右移按钮 title */
  moveRightTitle?: string;
  /** 单项移除按钮 title */
  removeSingleTitle?: string;
  /** 计数单位，默认 "项" */
  unit?: string;
  className?: string;
}

export function Transfer<T>({
  availableItems,
  selectedItems,
  getKey,
  filterOption,
  onChange,
  renderItem,
  renderRightExtra,
  leftTitle,
  rightTitle,
  leftPlaceholder = "搜索待选项...",
  rightPlaceholder = "搜索已选项...",
  leftEmptyText = "所有项目均已选择",
  leftSearchEmptyText = "未找到匹配的待选项",
  rightEmptyText = "暂未选择任何项目",
  rightSearchEmptyText = "未找到匹配的已选项",
  moveRightTitle = "移入已选",
  removeSingleTitle = "移除此项",
  unit = "项",
  className = "",
}: TransferProps<T>) {
  const [leftSearch, setLeftSearch] = useState("");
  const [rightSearch, setRightSearch] = useState("");
  const [leftChecked, setLeftChecked] = useState<string[]>([]);
  const [rightChecked, setRightChecked] = useState<string[]>([]);

  const selectedKeys = useMemo(
    () => selectedItems.map(getKey),
    [selectedItems, getKey],
  );
  const selectedSet = useMemo(() => new Set(selectedKeys), [selectedKeys]);

  const filteredAvailable = useMemo(
    () => availableItems.filter((item) => filterOption(item, leftSearch)),
    [availableItems, filterOption, leftSearch],
  );

  const filteredSelected = useMemo(
    () => selectedItems.filter((item) => filterOption(item, rightSearch)),
    [selectedItems, filterOption, rightSearch],
  );

  const activeLeftChecked = useMemo(
    () => leftChecked.filter((k) => !selectedSet.has(k)),
    [leftChecked, selectedSet],
  );

  const activeRightChecked = useMemo(
    () => rightChecked.filter((k) => selectedSet.has(k)),
    [rightChecked, selectedSet],
  );

  const handleMoveRight = () => {
    if (!activeLeftChecked.length) return;
    onChange(Array.from(new Set([...selectedKeys, ...activeLeftChecked])));
    setLeftChecked([]);
  };

  const handleMoveAllRight = () => {
    if (!filteredAvailable.length) return;
    const keys = filteredAvailable.map(getKey);
    onChange(Array.from(new Set([...selectedKeys, ...keys])));
    setLeftChecked([]);
  };

  const handleMoveLeft = () => {
    if (!activeRightChecked.length) return;
    const removeSet = new Set(activeRightChecked);
    onChange(selectedKeys.filter((k) => !removeSet.has(k)));
    setRightChecked([]);
  };

  const handleMoveAllLeft = () => {
    if (!filteredSelected.length) return;
    const removeSet = new Set(filteredSelected.map(getKey));
    onChange(selectedKeys.filter((k) => !removeSet.has(k)));
    setRightChecked([]);
  };

  const handleRemoveSingle = (key: string) => {
    onChange(selectedKeys.filter((k) => k !== key));
    setRightChecked((prev) => prev.filter((k) => k !== key));
  };

  const handleToggleAllLeft = () => {
    const visibleKeys = filteredAvailable.map(getKey);
    const allChecked = visibleKeys.every((k) => leftChecked.includes(k));
    if (allChecked) {
      setLeftChecked((prev) => prev.filter((k) => !visibleKeys.includes(k)));
    } else {
      setLeftChecked(Array.from(new Set([...leftChecked, ...visibleKeys])));
    }
  };

  const handleToggleAllRight = () => {
    const visibleKeys = filteredSelected.map(getKey);
    const allChecked = visibleKeys.every((k) => rightChecked.includes(k));
    if (allChecked) {
      setRightChecked((prev) => prev.filter((k) => !visibleKeys.includes(k)));
    } else {
      setRightChecked(Array.from(new Set([...rightChecked, ...visibleKeys])));
    }
  };

  const isAllLeftChecked =
    filteredAvailable.length > 0 &&
    filteredAvailable.every((item) => leftChecked.includes(getKey(item)));

  const isAllRightChecked =
    filteredSelected.length > 0 &&
    filteredSelected.every((item) => rightChecked.includes(getKey(item)));

  return (
    <div className={`flex flex-col sm:flex-row items-stretch gap-3 ${className}`}>
      {/* ================= 左栏 ================= */}
      <div className="flex-1 flex flex-col rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800/80 overflow-hidden shadow-2xs">
        <div className="p-3 border-b border-gray-100 dark:border-gray-700 bg-gray-50/70 dark:bg-gray-800 flex items-center justify-between gap-2">
          <label className="flex items-center gap-2 cursor-pointer text-[13px] font-semibold text-gray-700 dark:text-gray-200 select-none">
            <input
              type="checkbox"
              checked={isAllLeftChecked}
              onChange={handleToggleAllLeft}
              disabled={filteredAvailable.length === 0}
              className="rounded border-gray-300 text-brand-500 focus:ring-brand-500"
            />
            {leftTitle} ({availableItems.length})
          </label>
          <span className="text-[11px] text-gray-400">
            已勾选 {activeLeftChecked.length} {unit}
          </span>
        </div>

        <div className="p-2 border-b border-gray-100 dark:border-gray-700/60">
          <input
            type="text"
            placeholder={leftPlaceholder}
            value={leftSearch}
            onChange={(e) => setLeftSearch(e.target.value)}
            className="w-full px-2.5 py-1.5 text-[12.5px] rounded-lg border border-gray-200 dark:border-gray-700 dark:bg-gray-900 text-gray-800 dark:text-white placeholder:text-gray-400 focus:outline-hidden focus:border-brand-500"
          />
        </div>

        <div className="flex-1 max-h-72 overflow-y-auto p-1.5 space-y-1 scrollbar-thin">
          {filteredAvailable.length === 0 ? (
            <div className="py-8 text-center text-[12.5px] text-gray-400">
              {leftSearch ? leftSearchEmptyText : leftEmptyText}
            </div>
          ) : (
            filteredAvailable.map((item) => {
              const key = getKey(item);
              const isChecked = leftChecked.includes(key);
              return (
                <label
                  key={key}
                  className={`flex items-center gap-2.5 p-2 rounded-lg cursor-pointer transition select-none ${
                    isChecked
                      ? "bg-brand-50/70 dark:bg-brand-950/40 border border-brand-200 dark:border-brand-800/60"
                      : "hover:bg-gray-50 dark:hover:bg-gray-750 border border-transparent"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isChecked}
                    onChange={() =>
                      setLeftChecked((prev) =>
                        isChecked
                          ? prev.filter((k) => k !== key)
                          : [...prev, key],
                      )
                    }
                    className="rounded border-gray-300 text-brand-500 focus:ring-brand-500 shrink-0"
                  />
                  <div className="flex-1 min-w-0 text-left">
                    {renderItem(item, "left")}
                  </div>
                </label>
              );
            })
          )}
        </div>
      </div>

      {/* ================= 中间操作按钮栏 ================= */}
      <div className="flex sm:flex-col items-center justify-center gap-2 py-2 sm:py-0 shrink-0">
        <button
          type="button"
          onClick={handleMoveRight}
          disabled={activeLeftChecked.length === 0}
          title={moveRightTitle}
          className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-200 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
        >
          <svg
            className="w-4 h-4 sm:rotate-0 rotate-90"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M9 5l7 7-7 7"
            />
          </svg>
        </button>

        <button
          type="button"
          onClick={handleMoveLeft}
          disabled={activeRightChecked.length === 0}
          title="移出所选"
          className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-200 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
        >
          <svg
            className="w-4 h-4 sm:rotate-0 rotate-90"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M15 19l-7-7 7-7"
            />
          </svg>
        </button>

        <button
          type="button"
          onClick={handleMoveAllRight}
          disabled={filteredAvailable.length === 0}
          title="全部移入"
          className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-200 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
        >
          <svg
            className="w-4 h-4 sm:rotate-0 rotate-90"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M13 5l7 7-7 7M5 5l7 7-7 7"
            />
          </svg>
        </button>

        <button
          type="button"
          onClick={handleMoveAllLeft}
          disabled={filteredSelected.length === 0}
          title="全部移出"
          className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-200 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
        >
          <svg
            className="w-4 h-4 sm:rotate-0 rotate-90"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M11 19l-7-7 7-7M19 19l-7-7 7-7"
            />
          </svg>
        </button>
      </div>

      {/* ================= 右栏 ================= */}
      <div className="flex-1 flex flex-col rounded-xl border border-emerald-200 dark:border-emerald-900/60 bg-white dark:bg-gray-800/80 overflow-hidden shadow-2xs">
        <div className="p-3 border-b border-emerald-100 dark:border-emerald-900/40 bg-emerald-50/50 dark:bg-emerald-950/20 flex items-center justify-between gap-2">
          <label className="flex items-center gap-2 cursor-pointer text-[13px] font-semibold text-emerald-700 dark:text-emerald-300 select-none">
            <input
              type="checkbox"
              checked={isAllRightChecked}
              onChange={handleToggleAllRight}
              disabled={filteredSelected.length === 0}
              className="rounded border-emerald-300 text-emerald-600 focus:ring-emerald-500"
            />
            {rightTitle} ({selectedItems.length})
          </label>
          <span className="text-[11px] text-emerald-600/80 dark:text-emerald-400">
            已勾选 {activeRightChecked.length} {unit}
          </span>
        </div>

        <div className="p-2 border-b border-gray-100 dark:border-gray-700/60">
          <input
            type="text"
            placeholder={rightPlaceholder}
            value={rightSearch}
            onChange={(e) => setRightSearch(e.target.value)}
            className="w-full px-2.5 py-1.5 text-[12.5px] rounded-lg border border-gray-200 dark:border-gray-700 dark:bg-gray-900 text-gray-800 dark:text-white placeholder:text-gray-400 focus:outline-hidden focus:border-brand-500"
          />
        </div>

        <div className="flex-1 max-h-72 overflow-y-auto p-1.5 space-y-1 scrollbar-thin">
          {filteredSelected.length === 0 ? (
            <div className="py-8 text-center text-[12.5px] text-gray-400">
              {rightSearch ? rightSearchEmptyText : rightEmptyText}
            </div>
          ) : (
            filteredSelected.map((item) => {
              const key = getKey(item);
              const isChecked = rightChecked.includes(key);
              return (
                <div
                  key={key}
                  className={`flex items-center justify-between gap-2 p-2 rounded-lg transition select-none ${
                    isChecked
                      ? "bg-emerald-50/70 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/60"
                      : "hover:bg-gray-50 dark:hover:bg-gray-750 border border-transparent"
                  }`}
                >
                  <label className="flex items-center gap-2.5 flex-1 min-w-0 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() =>
                        setRightChecked((prev) =>
                          isChecked
                            ? prev.filter((k) => k !== key)
                            : [...prev, key],
                        )
                      }
                      className="rounded border-gray-300 text-emerald-600 focus:ring-emerald-500 shrink-0"
                    />
                    <div className="flex-1 min-w-0 text-left">
                      {renderItem(item, "right")}
                    </div>
                  </label>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {renderRightExtra?.(item)}
                    <button
                      type="button"
                      onClick={() => handleRemoveSingle(key)}
                      title={removeSingleTitle}
                      className="p-1 rounded text-gray-400 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-950/30 transition cursor-pointer"
                    >
                      <svg
                        className="w-3.5 h-3.5"
                        fill="none"
                        stroke="currentColor"
                        viewBox="0 0 24 24"
                      >
                        <path
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          strokeWidth={2}
                          d="M6 18L18 6M6 6l12 12"
                        />
                      </svg>
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}

export default Transfer;

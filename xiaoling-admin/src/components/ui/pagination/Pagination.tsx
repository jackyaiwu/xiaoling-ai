import React, { useState } from "react";
import Button from "../button/Button";
import { AngleLeftIcon, AngleRightIcon } from "../../../icons";

interface PaginationProps {
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (size: number) => void;
  pageSizeOptions?: number[];
}

const DEFAULT_PAGE_SIZE_OPTIONS = [10, 20, 50];

const Pagination: React.FC<PaginationProps> = ({
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
}) => {
  const [jumpInput, setJumpInput] = useState("");

  if (total <= 0) return null;

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = (safePage - 1) * pageSize + 1;
  const end = Math.min(safePage * pageSize, total);

  const applyJump = () => {
    const trimmed = jumpInput.trim();
    if (!trimmed) return;
    const parsed = Number(trimmed);
    setJumpInput("");
    if (!Number.isFinite(parsed)) return;
    const clamped = Math.min(Math.max(1, Math.floor(parsed)), totalPages);
    if (clamped !== safePage) {
      onPageChange(clamped);
    }
  };

  const handleJumpSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    applyJump();
  };

  const renderPageNumbers = () => {
    const pages: React.ReactNode[] = [];
    for (let i = 1; i <= totalPages; i++) {
      if (
        i === 1 ||
        i === totalPages ||
        (i >= safePage - 1 && i <= safePage + 1)
      ) {
        pages.push(
          <Button
            key={i}
            size="sm"
            variant={i === safePage ? "primary" : "outline"}
            onClick={() => onPageChange(i)}
            className="!p-0 w-8 h-8 text-[12.5px]"
          >
            {i}
          </Button>,
        );
      } else if (
        (i === safePage - 2 && i > 1) ||
        (i === safePage + 2 && i < totalPages)
      ) {
        pages.push(
          <span key={`ellipsis-${i}`} className="px-1 text-gray-400">
            ...
          </span>,
        );
      }
    }
    return pages;
  };

  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-4 mt-4 border-t border-gray-100 dark:border-gray-800 text-[12.5px] text-gray-500 dark:text-gray-400">
      <div>
        共 <span className="font-mono font-semibold text-gray-700 dark:text-gray-200">{total}</span> 条 · 第{" "}
        <span className="font-mono">{start}</span>-
        <span className="font-mono">{end}</span> 条
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        {onPageSizeChange && (
          <select
            value={pageSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            aria-label="每页显示条数"
            className="h-8 px-2.5 text-[12.5px] rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-200 focus:outline-none focus:border-brand-500 cursor-pointer"
          >
            {pageSizeOptions.map((opt) => (
              <option key={opt} value={opt}>
                {opt} 条/页
              </option>
            ))}
          </select>
        )}

        <div className="flex items-center gap-1">
          <Button
            size="sm"
            variant="outline"
            onClick={() => onPageChange(Math.max(1, safePage - 1))}
            disabled={safePage <= 1}
            className="!px-2 !py-1 h-8"
          >
            <AngleLeftIcon className="w-4 h-4" />
          </Button>
          <div className="flex items-center gap-1">{renderPageNumbers()}</div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => onPageChange(Math.min(totalPages, safePage + 1))}
            disabled={safePage >= totalPages}
            className="!px-2 !py-1 h-8"
          >
            <AngleRightIcon className="w-4 h-4" />
          </Button>
        </div>

        {totalPages > 1 && (
          <form onSubmit={handleJumpSubmit} className="flex items-center gap-1.5">
            <span>跳至</span>
            <input
              type="number"
              min={1}
              max={totalPages}
              value={jumpInput}
              onChange={(e) => setJumpInput(e.target.value)}
              onBlur={applyJump}
              placeholder={String(safePage)}
              className="w-12 h-8 px-1.5 text-center font-mono text-[12.5px] rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-200 focus:outline-none focus:border-brand-500"
            />
            <span>页</span>
          </form>
        )}
      </div>
    </div>
  );
};

export default Pagination;

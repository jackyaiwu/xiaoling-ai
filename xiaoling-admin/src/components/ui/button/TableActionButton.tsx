import React from "react";

export type TableActionTone =
  | "primary"
  | "danger"
  | "warning"
  | "success"
  | "neutral"
  | "indigo";

interface TableActionButtonProps {
  children: React.ReactNode;
  tone?: TableActionTone;
  onClick?: () => void;
  disabled?: boolean;
  title?: string;
  className?: string;
}

const TONE_CLASSES: Record<TableActionTone, string> = {
  primary:
    "border-brand-200 dark:border-brand-800 bg-brand-50/70 dark:bg-brand-950/30 text-brand-600 dark:text-brand-300 hover:bg-brand-100 dark:hover:bg-brand-950/50",
  danger:
    "border-rose-200 dark:border-rose-800 bg-rose-50/70 dark:bg-rose-950/30 text-rose-600 dark:text-rose-300 hover:bg-rose-100 dark:hover:bg-rose-950/50",
  warning:
    "border-amber-200 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/30 text-amber-700 dark:text-amber-300 hover:bg-amber-100 dark:hover:bg-amber-950/50",
  success:
    "border-emerald-200 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-950/50",
  neutral:
    "border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700",
  indigo:
    "border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/30 text-indigo-600 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-950/50",
};

/**
 * 表格「操作」列专用紧凑按钮（与弹窗/表单大号 <Button> 区分）
 */
const TableActionButton: React.FC<TableActionButtonProps> = ({
  children,
  tone = "primary",
  onClick,
  disabled = false,
  title,
  className = "",
}) => {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`px-2.5 py-1 rounded-lg text-[12px] font-medium border transition cursor-pointer whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </button>
  );
};

export default TableActionButton;

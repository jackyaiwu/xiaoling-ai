import React from "react";

interface ActionBadgeProps {
  children: React.ReactNode;
  active?: boolean;
  showArrow?: boolean;
  onClick?: () => void;
  title?: string;
  disabled?: boolean;
  className?: string;
}

/**
 * 表格单元格内可点击交互胶囊标签（如「N 个 API >」「N 个用户 >」「N 个角色 >」「N 个模型 >」）
 * 与纯展示型 <Badge> 区分：自带 hover 反馈与右侧指示箭头，明确传达可点击交互语义
 */
const ActionBadge: React.FC<ActionBadgeProps> = ({
  children,
  active = true,
  showArrow = true,
  onClick,
  title,
  disabled = false,
  className = "",
}) => {
  const colorCls = active
    ? "bg-blue-50 dark:bg-blue-950/40 text-brand-600 dark:text-brand-300 hover:bg-brand-100 dark:hover:bg-blue-950/60"
    : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400 hover:bg-gray-200 dark:hover:bg-gray-700";

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[12px] font-medium transition cursor-pointer whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed ${colorCls} ${className}`}
    >
      <span>{children}</span>
      {showArrow && (
        <svg
          className="w-3 h-3 opacity-70 shrink-0"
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
      )}
    </button>
  );
};

export default ActionBadge;

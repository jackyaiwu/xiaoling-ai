import React from "react";
import { Modal } from "./Modal";
import Button from "../button/Button";

export interface ConfirmModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  /** 简单文本/内联提示内容 */
  description?: React.ReactNode;
  /** 复杂确认内容（如摘要卡片、二次勾选框、表单输入等） */
  children?: React.ReactNode;
  confirmText?: string;
  loadingText?: string;
  cancelText?: string;
  loading?: boolean;
  confirmDisabled?: boolean;
  /** danger: 红色危险操作（默认）；primary: 品牌主色确认 */
  variant?: "danger" | "primary";
  /** 弹窗宽度，默认 max-w-md */
  maxWidthClass?: string;
}

export const ConfirmModal: React.FC<ConfirmModalProps> = ({
  isOpen,
  onClose,
  onConfirm,
  title,
  subtitle,
  description,
  children,
  confirmText = "确认",
  loadingText = "处理中...",
  cancelText = "取消",
  loading = false,
  confirmDisabled = false,
  variant = "danger",
  maxWidthClass = "max-w-md",
}) => {
  const handleSafeClose = () => {
    if (!loading) {
      onClose();
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleSafeClose}
      className={`${maxWidthClass} p-6`}
    >
      <div className="space-y-4">
        <div
          className={
            subtitle
              ? "border-b border-gray-100 dark:border-gray-800 pb-3"
              : undefined
          }
        >
          <h3 className="text-[15px] font-semibold text-gray-800 dark:text-white">
            {title}
          </h3>
          {subtitle && (
            <p className="text-[12.5px] text-gray-500 dark:text-gray-400 mt-1">
              {subtitle}
            </p>
          )}
        </div>

        {description && (
          <p className="text-[13px] leading-relaxed text-gray-600 dark:text-gray-300">
            {description}
          </p>
        )}

        {children}

        <div className="flex items-center justify-end gap-3 pt-2">
          <Button
            variant="outline"
            type="button"
            onClick={handleSafeClose}
            disabled={loading}
            className="text-[13px] cursor-pointer"
          >
            {cancelText}
          </Button>
          <Button
            variant="primary"
            type="button"
            disabled={loading || confirmDisabled}
            onClick={onConfirm}
            className={
              variant === "danger"
                ? "bg-red-600 hover:bg-red-700 disabled:bg-red-400 text-white text-[13px] cursor-pointer"
                : "text-[13px] cursor-pointer"
            }
          >
            {loading ? loadingText : confirmText}
          </Button>
        </div>
      </div>
    </Modal>
  );
};

export default ConfirmModal;

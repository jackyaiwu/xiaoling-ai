import { useCallback } from "react";
import { ToastVariant, useToast } from "../context/ToastContext";

export interface FeedbackMessage {
  variant: ToastVariant;
  title: string;
  message: string;
  durationMs?: number;
}

/**
 * 统一操作反馈 Hook：桥接全局居中浮层 Toast
 */
export function useFeedback(defaultDurationMs?: number) {
  const { showToast } = useToast();

  const setFeedback = useCallback(
    (msg: FeedbackMessage | null) => {
      if (!msg) return;
      showToast({
        variant: msg.variant,
        title: msg.title,
        message: msg.message,
        durationMs: msg.durationMs ?? defaultDurationMs,
      });
    },
    [showToast, defaultDurationMs]
  );

  return [null, setFeedback] as const;
}

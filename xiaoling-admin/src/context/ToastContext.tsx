import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";

export type ToastVariant = "success" | "error" | "warning" | "info";

export interface ToastInput {
  variant: ToastVariant;
  title: string;
  message?: string;
  durationMs?: number;
}

interface ToastItem extends ToastInput {
  id: string;
  durationMs: number;
}

interface ToastContextValue {
  showToast: (toast: ToastInput) => string;
  dismissToast: (id: string) => void;
  clearToasts: () => void;
}

const DEFAULT_DURATION_MS: Record<ToastVariant, number> = {
  success: 2000,
  info: 2000,
  warning: 4000,
  error: 4000,
};

const MAX_VISIBLE_TOASTS = 3;

const ToastContext = createContext<ToastContextValue | null>(null);

const VARIANT_STYLES: Record<
  ToastVariant,
  {
    border: string;
    iconWrap: string;
    icon: React.ReactNode;
  }
> = {
  success: {
    border: "border-success-500/40 dark:border-success-500/40",
    iconWrap:
      "bg-success-50 text-success-600 dark:bg-success-500/15 dark:text-success-400",
    icon: (
      <svg
        className="w-5 h-5"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M20 6 9 17l-5-5" />
      </svg>
    ),
  },
  error: {
    border: "border-error-500/45 dark:border-error-500/45",
    iconWrap:
      "bg-error-50 text-error-600 dark:bg-error-500/15 dark:text-error-400",
    icon: (
      <svg
        className="w-5 h-5"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <circle cx="12" cy="12" r="9" />
        <line x1="12" y1="8" x2="12" y2="12.5" />
        <line x1="12" y1="16" x2="12.01" y2="16" />
      </svg>
    ),
  },
  warning: {
    border: "border-warning-500/45 dark:border-warning-500/45",
    iconWrap:
      "bg-warning-50 text-warning-600 dark:bg-warning-500/15 dark:text-warning-400",
    icon: (
      <svg
        className="w-5 h-5"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z" />
        <line x1="12" y1="9" x2="12" y2="13" />
        <line x1="12" y1="17" x2="12.01" y2="17" />
      </svg>
    ),
  },
  info: {
    border: "border-blue-light-500/40 dark:border-blue-light-500/40",
    iconWrap:
      "bg-blue-light-50 text-blue-light-600 dark:bg-blue-light-500/15 dark:text-blue-light-400",
    icon: (
      <svg
        className="w-5 h-5"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <circle cx="12" cy="12" r="9" />
        <line x1="12" y1="16" x2="12" y2="12" />
        <line x1="12" y1="8" x2="12.01" y2="8" />
      </svg>
    ),
  },
};

const ToastCard: React.FC<{
  item: ToastItem;
  onDismiss: (id: string) => void;
}> = ({ item, onDismiss }) => {
  const timerRef = useRef<number | null>(null);
  const remainingRef = useRef<number>(item.durationMs);
  const startedAtRef = useRef<number>(Date.now());

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startTimer = useCallback(() => {
    if (remainingRef.current <= 0) return;
    clearTimer();
    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(() => {
      onDismiss(item.id);
    }, remainingRef.current);
  }, [clearTimer, item.id, onDismiss]);

  useEffect(() => {
    startTimer();
    return clearTimer;
  }, [startTimer, clearTimer]);

  const handleMouseEnter = () => {
    if (timerRef.current !== null) {
      const elapsed = Date.now() - startedAtRef.current;
      remainingRef.current = Math.max(remainingRef.current - elapsed, 300);
      clearTimer();
    }
  };

  const handleMouseLeave = () => {
    startTimer();
  };

  const style = VARIANT_STYLES[item.variant];

  return (
    <div
      role={item.variant === "error" ? "alert" : "status"}
      aria-live={item.variant === "error" ? "assertive" : "polite"}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      className={`pointer-events-auto w-full max-w-md rounded-2xl border ${style.border} bg-white/95 dark:bg-gray-900/95 backdrop-blur-md shadow-[0_20px_50px_-12px_rgba(16,24,40,0.28)] dark:shadow-[0_20px_50px_-12px_rgba(0,0,0,0.65)] px-4 py-3.5 transition-all duration-200`}
    >
      <div className="flex items-start gap-3">
        <div
          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${style.iconWrap}`}
        >
          {style.icon}
        </div>
        <div className="min-w-0 flex-1 pt-0.5">
          <div className="text-[14px] font-semibold text-gray-900 dark:text-white leading-snug">
            {item.title}
          </div>
          {item.message && (
            <div className="mt-1 text-[13px] text-gray-600 dark:text-gray-300 leading-relaxed break-words">
              {item.message}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={() => onDismiss(item.id)}
          aria-label="关闭提示"
          title="关闭"
          className="ml-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-gray-800 dark:hover:text-gray-200 transition-colors cursor-pointer"
        >
          <svg
            className="w-4 h-4"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>
    </div>
  );
};

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const clearToasts = useCallback(() => {
    setToasts([]);
  }, []);

  const showToast = useCallback((input: ToastInput) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const durationMs =
      input.durationMs ?? DEFAULT_DURATION_MS[input.variant] ?? 2000;
    setToasts((prev) => {
      const next = [...prev, { ...input, id, durationMs }];
      return next.length > MAX_VISIBLE_TOASTS
        ? next.slice(next.length - MAX_VISIBLE_TOASTS)
        : next;
    });
    return id;
  }, []);

  return (
    <ToastContext.Provider value={{ showToast, dismissToast, clearToasts }}>
      {children}
      {toasts.length > 0 && (
        <div
          aria-label="全局通知"
          className="fixed inset-0 z-[100000] pointer-events-none flex flex-col items-center justify-center gap-3 px-4"
        >
          {toasts.map((item) => (
            <ToastCard key={item.id} item={item} onDismiss={dismissToast} />
          ))}
        </div>
      )}
    </ToastContext.Provider>
  );
};

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return ctx;
}

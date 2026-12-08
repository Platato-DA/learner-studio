// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { subscribeNotifications, type Notification } from "@/lib/notifications";

/**
 * Renders the toast stack in the bottom-right. Mounted once at the
 * workspace layout level — every call to `notify()` from anywhere in the
 * app appears here.
 *
 * Each toast lives for its own `durationMs`, then auto-dismisses. Users
 * can also dismiss manually via the X button. The viewport itself is
 * `aria-live="polite"` so assistive tech announces new toasts as they
 * arrive, without barging in on whatever the user was reading.
 */
export default function ToastViewport() {
  const { t } = useTranslation();
  const [toasts, setToasts] = useState<Notification[]>([]);

  useEffect(() => {
    const timers = new Set<number>();
    const unsubscribe = subscribeNotifications((toast) => {
      setToasts((prev) => [...prev, toast]);
      const timer = window.setTimeout(() => {
        timers.delete(timer);
        setToasts((prev) => prev.filter((t) => t.id !== toast.id));
      }, toast.durationMs);
      timers.add(timer);
    });
    return () => {
      unsubscribe();
      timers.forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  const dismiss = (id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  return (
    <div
      role="status"
      aria-live="polite"
      aria-atomic="false"
      className="pointer-events-none fixed bottom-[calc(3.5rem+env(safe-area-inset-bottom))] right-3 z-[200] flex max-w-[calc(100vw-1.5rem)] flex-col gap-2 min-[951px]:bottom-5 min-[951px]:right-5"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={`dt-toast pointer-events-auto flex max-w-sm items-center gap-2 rounded-xl border py-1 pl-4 pr-1 shadow-lg ${toneClass(
            toast.tone,
          )}`}
        >
          <span className="min-w-0 flex-1 break-words py-2 text-[13px] leading-relaxed">
            {toast.message}
          </span>
          <button
            type="button"
            onClick={() => dismiss(toast.id)}
            className="motion-press flex h-11 w-11 shrink-0 items-center justify-center rounded-lg opacity-70 hover:bg-[var(--muted)] hover:opacity-100"
            aria-label={t("Dismiss")}
          >
            <X size={14} strokeWidth={1.8} />
          </button>
        </div>
      ))}
    </div>
  );
}

function toneClass(tone: Notification["tone"]): string {
  switch (tone) {
    case "error":
      return "border-[var(--destructive)]/30 bg-[var(--card)] text-[var(--destructive)]";
    case "success":
      return "border-emerald-500/30 bg-[var(--card)] text-emerald-700 dark:text-emerald-300";
    default:
      return "border-[var(--border)] bg-[var(--card)] text-[var(--foreground)]";
  }
}

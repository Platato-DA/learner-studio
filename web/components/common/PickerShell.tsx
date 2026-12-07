// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import { useSurfacePresence } from "@/hooks/useSurfacePresence";
import { dialogTabStops, trapDialogTab } from "@/lib/dialog-focus";
import SurfaceContents from "./SurfaceContents";

// Suspend ambient status animation while a picker takes over the screen.
let openShellCount = 0;

export interface PickerShellProps {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  labelledBy?: string;
  ariaLabel?: string;
  zIndex?: number;
  align?: "center" | "start";
  className?: string;
  backdropClass?: string;
}

export default function PickerShell({
  open,
  onClose,
  children,
  labelledBy,
  ariaLabel,
  zIndex = 85,
  align = "center",
  className,
  backdropClass = "bg-[var(--overlay)]",
}: PickerShellProps) {
  const { present, surfaceRef } = useSurfacePresence(open);
  useCloseOnNavigation(open, onClose);
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    openShellCount++;
    document.body.setAttribute("data-picker-open", "");
    return () => {
      openShellCount--;
      if (openShellCount === 0) document.body.removeAttribute("data-picker-open");
    };
  }, [open]);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    const invoker = document.activeElement;
    const frame = window.requestAnimationFrame(() => {
      if (dialog.closest("[inert]") || dialog.contains(document.activeElement)) return;
      const controls = dialogTabStops(dialog);
      const target = controls.find((control) => control.hasAttribute("data-autofocus")) ??
        controls.find((control) => control.matches('input[type="search"], input[type="text"], input:not([type]), textarea')) ??
        controls[0] ?? dialog;
      target.focus({ preventScroll: true });
    });
    return () => {
      window.cancelAnimationFrame(frame);
      queueMicrotask(() => {
        const focused = document.activeElement;
        if (invoker instanceof HTMLElement && invoker.isConnected &&
            (focused === document.body || dialog.contains(focused))) {
          invoker.focus({ preventScroll: true });
        }
      });
    };
  }, [open]);

  if (!present) return null;

  return (
    <div
      ref={surfaceRef}
      data-open={open}
      aria-hidden={!open || undefined}
      inert={!open}
      onMouseDown={(event) => {
        if (open && event.target === event.currentTarget) onClose();
      }}
      className={`dt-surface fixed inset-0 flex ${align === "center" ? "items-center justify-center" : "items-start"} ${className?.replace(/backdrop-blur-\w+/g, "") ?? ""}`}
      style={{ zIndex }}
    >
      <div aria-hidden className={`pointer-events-none absolute inset-0 ${backdropClass}`} />
      <div
        ref={dialogRef}
        className="dt-dialog-card relative rounded-2xl bg-[var(--card)]"
        role="dialog"
        tabIndex={-1}
        aria-modal={open || undefined}
        aria-labelledby={labelledBy}
        aria-label={labelledBy ? undefined : ariaLabel}
        onKeyDown={(event) => {
          if (event.defaultPrevented) return;
          if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            onClose();
          } else if (dialogRef.current) {
            trapDialogTab(dialogRef.current, event);
          }
        }}
      >
        <SurfaceContents open={open}>{children}</SurfaceContents>
      </div>
    </div>
  );
}

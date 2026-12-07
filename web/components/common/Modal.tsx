// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useSurfacePresence } from "@/hooks/useSurfacePresence";
import { dialogTabStops, trapDialogTab } from "@/lib/dialog-focus";
import SurfaceContents from "./SurfaceContents";

interface ModalProps {
  isOpen: boolean;
  onClose: () => void;
  onNavigateAway?: () => void;
  title?: string;
  titleIcon?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  role?: "dialog" | "alertdialog";
  descriptionId?: string;
  width?: "sm" | "md" | "lg" | "xl";
  closeOnBackdrop?: boolean;
  suspended?: boolean;
  closeOnEscape?: boolean;
  showCloseButton?: boolean;
  closeButtonDisabled?: boolean;
}

const widthClasses = {
  sm: "w-[400px] max-w-[calc(100vw-2rem)]",
  md: "w-[500px] max-w-[calc(100vw-2rem)]",
  lg: "w-[600px] max-w-[calc(100vw-2rem)]",
  xl: "w-[800px] max-w-[calc(100vw-2rem)]",
};

/**
 * Shared Modal base component.
 *
 * Provides the full dialog-behavior contract: Escape close, optional
 * backdrop click close, role=dialog + aria-modal, initial
 * focus into the dialog, focus restoration on close, and a focus trap that
 * keeps Tab cycling inside the dialog. The contract matches PickerShell so
 * Modal and the picker overlays behave the same way from an a11y / keyboard
 * perspective.
 */
export default function Modal({
  isOpen,
  onClose,
  onNavigateAway,
  title,
  titleIcon,
  children,
  footer,
  role = "dialog",
  descriptionId,
  width = "md",
  closeOnBackdrop = true,
  suspended = false,
  closeOnEscape = true,
  showCloseButton = true,
  closeButtonDisabled = false,
}: ModalProps) {
  const { t } = useTranslation();
  const dialogRef = useRef<HTMLDivElement>(null);
  const { present, surfaceRef } = useSurfacePresence(isOpen);
  const interactive = isOpen && !suspended;
  const titleId = useId();
  useCloseOnNavigation(isOpen, onNavigateAway ?? onClose);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!isOpen || !dialog) return;
    const invoker = document.activeElement;
    // The dialog handles Escape locally, so focus must be inside it from the opening commit.
    if (!dialog.closest("[inert]") && !dialog.contains(invoker)) {
      const target = dialog.querySelector<HTMLElement>("[data-autofocus]:not(:disabled)") ??
        dialogTabStops(dialog)[0] ?? dialog;
      target.focus({ preventScroll: true });
    }
    return () => {
      // A replacement dialog or the current page can already own focus.
      queueMicrotask(() => {
        const focused = document.activeElement;
        if (invoker instanceof HTMLElement && invoker.isConnected &&
            (focused === document.body || dialog.contains(focused))) {
          invoker.focus({ preventScroll: true });
        }
      });
    };
  }, [isOpen]);

  if (!present) return null;

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.defaultPrevented) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (closeOnEscape) onClose();
      return;
    }
    if (dialogRef.current) trapDialogTab(dialogRef.current, e);
  };

  const handleBackdropMouseDown = (e: React.MouseEvent) => {
    if (!interactive || e.target !== e.currentTarget) return;
    e.preventDefault();
    if (closeOnBackdrop) onClose();
  };

  return (
    <div
      ref={surfaceRef}
      data-open={isOpen}
      // mousedown rather than click so dragging out of an input doesn't
      // accidentally close on mouseup.
      inert={!interactive}
      aria-hidden={!interactive || undefined}
      onMouseDown={handleBackdropMouseDown}
      className={`dt-surface fixed inset-0 flex items-center justify-center bg-[var(--overlay)] ${role === "alertdialog" ? "z-[60]" : "z-50"}`}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role={role}
        aria-modal={interactive || undefined}
        aria-labelledby={title ? titleId : undefined}
        aria-label={title ? undefined : t("Dialog")}
        aria-describedby={descriptionId}
        onKeyDown={handleKeyDown}
        onMouseDown={(e) => e.stopPropagation()}
        className={`dt-dialog-card flex max-h-[calc(100dvh-2rem)] min-w-0 flex-col rounded-2xl border border-[var(--border)] bg-[var(--card)] shadow-2xl ${widthClasses[width]}`}
      >
        <SurfaceContents open={isOpen}>
          {(title || titleIcon || showCloseButton) && (
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--border)] p-4">
              <h3
                id={titleId}
                className="flex min-w-0 items-center gap-2 break-words font-bold text-[var(--foreground)]"
              >
                {titleIcon}
                {title}
              </h3>
              {showCloseButton && (
                <button
                  type="button"
                  onClick={onClose}
                  disabled={closeButtonDisabled}
                  aria-label={t("Close")}
                  className="motion-press flex h-11 w-11 shrink-0 items-center justify-center rounded-lg p-1 enabled:hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-40"
                >
                  <X className="w-5 h-5 text-[var(--muted-foreground)]" />
                </button>
              )}
            </div>
          )}

          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">{children}</div>

          {footer && (
            <div className="shrink-0 border-t border-[var(--border)] p-4">{footer}</div>
          )}
        </SurfaceContents>
      </div>
    </div>
  );
}

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useId, useLayoutEffect, useRef, type ReactNode, type Ref } from "react";
import { LoaderCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import Modal from "@/components/common/Modal";

const actionClass = "motion-press inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50";

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  /** Body content — plain text or richer markup (e.g. an avatar row). */
  children?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  cancelRef?: Ref<HTMLButtonElement>;
  /** "danger" renders a red confirm button for destructive actions. */
  tone?: "default" | "danger";
  /** Disables the buttons and swaps the confirm label while pending. */
  busy?: boolean;
  confirmDisabled?: boolean;
  busyLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * Small confirmation modal in the app's dialog style (overlay + card),
 * replacing bare window.confirm() prompts. Closes on Escape and on
 * overlay click; the cancel button takes initial focus so a stray Enter
 * never triggers a destructive action.
 */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  cancelLabel,
  cancelRef,
  tone = "default",
  busy = false,
  confirmDisabled = false,
  busyLabel,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const { t } = useTranslation();
  const resolvedCancelLabel = cancelLabel ?? t("Cancel");
  const descriptionId = useId();
  const footerRef = useRef<HTMLDivElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const wasBusy = useRef(false);

  useLayoutEffect(() => {
    if (open && busy) footerRef.current?.focus({ preventScroll: true });
    else if (open && wasBusy.current) confirmRef.current?.focus({ preventScroll: true });
    wasBusy.current = open && busy;
  }, [open, busy]);

  return (
    <Modal
      isOpen={open}
      onClose={onCancel}
      title={title}
      role="alertdialog"
      descriptionId={children ? descriptionId : undefined}
      width="sm"
      closeOnEscape={!busy}
      closeOnBackdrop={!busy}
      closeButtonDisabled={busy}
      footer={(
        <div
          ref={footerRef}
          tabIndex={-1}
          className="flex flex-wrap items-center justify-end gap-2 outline-none"
        >
          <button ref={cancelRef} type="button" data-autofocus onClick={onCancel} disabled={busy}
            className={`${actionClass} text-muted-foreground enabled:hover:bg-muted enabled:hover:text-foreground`}>
            {resolvedCancelLabel}
          </button>
          <button
            ref={confirmRef}
            type="button"
            className={`${actionClass} enabled:hover:opacity-90 ${tone === "danger"
              ? "bg-destructive text-destructive-foreground"
              : "bg-primary text-primary-foreground"}`}
            onClick={onConfirm}
            disabled={busy || confirmDisabled}
            aria-busy={busy || undefined}
          >
            {busy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
            {busy ? (busyLabel ?? confirmLabel) : confirmLabel}
          </button>
        </div>
      )}
    >
      {children && (
        <div id={descriptionId} className="px-4 py-3 text-sm text-[var(--muted-foreground)]">
          {children}
        </div>
      )}
    </Modal>
  );
}

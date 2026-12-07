// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import {
  ArrowLeft,
  Copy,
  CornerUpRight,
  MoreHorizontal,
  Pencil,
  Trash2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import Tooltip from "@/shared/ui/Tooltip";
import type { NotebookSummary } from "@/lib/notebook-api";

type Panel = "root" | "move" | "copy";

interface NotebookRecordActionsProps {
  targets: NotebookSummary[];
  disabled?: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onRelocate: (targetNotebookId: string, mode: "move" | "copy") => void;
}

/**
 * The per-record action menu.
 *
 * One always-present trigger rather than a cluster of icons that appears on
 * hover: the row keeps a stable shape, the affordance is discoverable, and
 * every destination fits in one place. Picking a notebook swaps the menu's
 * panel in place instead of opening a nested popover — no second layer to
 * position, and the back arrow keeps the path obvious.
 */
export default function NotebookRecordActions({
  targets,
  disabled = false,
  onEdit,
  onDelete,
  onRelocate,
}: NotebookRecordActionsProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState<Panel>("root");
  const menuId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const close = useCallback((returnFocus = false) => {
    setOpen(false);
    setPanel("root");
    if (returnFocus) triggerRef.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    if (!open) return;
    const onOutside = (event: Event) => {
      if (!containerRef.current?.contains(event.target as Node)) close();
    };
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("focusin", onOutside);
    return () => {
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("focusin", onOutside);
    };
  }, [close, open]);

  useEffect(() => {
    if (open) menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus({ preventScroll: true });
  }, [open, panel]);

  const onMenuKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
      return;
    }
    if (event.key === "Tab") {
      close(true);
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]'));
    if (!items.length) return;
    event.preventDefault();
    const current = items.findIndex(item => item === document.activeElement);
    const step = event.key === "ArrowUp" ? -1 : 1;
    let next = (current + step + items.length) % items.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = items.length - 1;
    items[next]?.focus();
  };

  return (
    <div ref={containerRef} className="relative shrink-0">
      <Tooltip label={t("Record actions")} side="bottom" suppressed={open}>
        <button
          ref={triggerRef}
          type="button"
          disabled={disabled}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          aria-label={t("Record actions")}
          onClick={() => (open ? close() : setOpen(true))}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setOpen(true);
            }
          }}
          className={`inline-flex h-8 w-8 items-center justify-center rounded-lg text-[var(--muted-foreground)] transition-colors duration-[var(--motion-fast)] ease-[var(--motion-ease-out)] hover:bg-[var(--muted)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)] disabled:opacity-30 [@media(pointer:coarse)]:h-10 [@media(pointer:coarse)]:w-10 ${
            open ? "bg-[var(--muted)] text-[var(--foreground)]" : ""
          }`}
        >
          <MoreHorizontal size={16} aria-hidden="true" />
        </button>
      </Tooltip>

      {open && (
        <div
          id={menuId}
          ref={menuRef}
          role="menu"
          aria-label={t("Record actions")}
          onKeyDown={onMenuKey}
          className="absolute right-0 top-full z-50 mt-1 w-[min(240px,calc(100vw-32px))] overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--popover)] shadow-lg"
        >
          {panel === "root" ? (
            <div className="p-1">
              <MenuItem
                icon={Pencil}
                label={t("Edit record")}
                onClick={() => {
                  close(true);
                  onEdit();
                }}
              />
              {targets.length > 0 && (
                <>
                  <MenuItem
                    icon={CornerUpRight}
                    label={t("Move to")}
                    hasSubmenu
                    onClick={() => setPanel("move")}
                  />
                  <MenuItem
                    icon={Copy}
                    label={t("Copy to")}
                    hasSubmenu
                    onClick={() => setPanel("copy")}
                  />
                </>
              )}
              <div className="my-1 h-px bg-[var(--border)]/60" />
              <MenuItem
                icon={Trash2}
                label={t("Delete")}
                tone="danger"
                onClick={() => {
                  close(true);
                  onDelete();
                }}
              />
            </div>
          ) : (
            <div className="p-1">
              <button
                type="button"
                role="menuitem"
                tabIndex={-1}
                aria-label={t("Back")}
                onClick={() => setPanel("root")}
                className="mb-0.5 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[11px] font-medium uppercase tracking-wide text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)]/60 hover:text-[var(--foreground)]"
              >
                <ArrowLeft size={12} />
                {panel === "move" ? t("Move to") : t("Copy to")}
              </button>
              <div className="max-h-[220px] overflow-y-auto">
                {targets.map((notebook) => (
                  <button
                    key={notebook.id}
                    type="button"
                    role="menuitem"
                    tabIndex={-1}
                    onClick={() => {
                      close(true);
                      onRelocate(
                        notebook.id,
                        panel === "move" ? "move" : "copy",
                      );
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12.5px] text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/70"
                  >
                    <span
                      aria-hidden
                      className="h-2 w-2 shrink-0 rounded-full"
                      style={{ backgroundColor: notebook.color || "#6366F1" }}
                    />
                    <span className="min-w-0 flex-1 truncate">
                      {notebook.name}
                    </span>
                    <span className="shrink-0 text-[10.5px] tabular-nums text-[var(--muted-foreground)]">
                      {notebook.record_count ?? 0}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function MenuItem({
  icon: Icon,
  label,
  onClick,
  tone = "default",
  hasSubmenu = false,
}: {
  icon: typeof Pencil;
  label: string;
  onClick: () => void;
  tone?: "default" | "danger";
  hasSubmenu?: boolean;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      onClick={onClick}
      className={`flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[12.5px] transition-colors ${
        tone === "danger"
          ? "text-[var(--destructive)] hover:bg-[var(--destructive)]/10"
          : "text-[var(--foreground)] hover:bg-[var(--muted)]/70"
      }`}
    >
      <Icon size={13} className="shrink-0 opacity-70" />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {hasSubmenu && (
        <span aria-hidden className="shrink-0 text-[var(--muted-foreground)]">
          ›
        </span>
      )}
    </button>
  );
}

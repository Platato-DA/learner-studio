// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { MoreHorizontal } from "lucide-react";
import { useId, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type WorkspaceMenuHost,
  type WorkspaceMenuItem,
  type WorkspaceMenuSection,
} from "@/components/reading/workspace-menu-context";
import { MenuItem } from "./WorkspaceChrome";
import { useOutsideClick } from "@/hooks/use-outside-click";
import Tooltip from "@/shared/ui/Tooltip";

export type WorkspaceMenuSections = Partial<
  Record<WorkspaceMenuSection, WorkspaceMenuItem[]>
>;

/**
 * The collector behind the workspace's single ⋯.
 *
 * The reader and the companion hand their ⋯ items up through the host, so
 * the page has one ⋯ instead of three a hand's width apart.
 */
export function useWorkspaceMenuHost(): {
  host: WorkspaceMenuHost;
  sections: WorkspaceMenuSections;
} {
  const [sections, setSections] = useState<WorkspaceMenuSections>({});
  const host = useMemo<WorkspaceMenuHost>(
    () => ({
      register: (section, items) =>
        setSections((current) =>
          current[section] === (items ?? undefined)
            ? current
            : { ...current, [section]: items ?? undefined },
        ),
    }),
    [],
  );
  return { host, sections };
}

export function WorkspaceMenu({
  collection,
  sections,
}: {
  /** What acts on the whole collection; always first. */
  collection: WorkspaceMenuItem[];
  sections: WorkspaceMenuSections;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  useOutsideClick(rootRef, open, () => setOpen(false));

  const closeAndFocus = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  const groups: Array<[string, string, WorkspaceMenuItem[]]> = [
    ["collection", t("Collection"), collection],
    ["material", t("Document"), [...(sections.page ?? []), ...(sections.material ?? [])]],
    ["conversation", t("Conversation"), sections.conversation ?? []],
  ];
  const visibleGroups = groups.filter(([, , items]) => items.length > 0);
  if (!visibleGroups.length) return null;

  return (
    <div
      ref={rootRef}
      className="relative shrink-0"
      onBlur={event => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={event => {
        if (event.key !== "Escape" || !open) return;
        event.preventDefault();
        event.stopPropagation();
        closeAndFocus();
      }}
    >
      <Tooltip label={t("More")} suppressed={open}>
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen((current) => !current)}
          className="flex size-8 items-center justify-center rounded-md text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] aria-expanded:bg-[var(--muted)]"
          aria-label={t("More")}
          aria-controls={menuId}
          aria-expanded={open}
        >
          <MoreHorizontal size={14} />
        </button>
      </Tooltip>
      <div
        id={menuId}
        role="group"
        aria-label={t("More")}
        aria-hidden={!open || undefined}
        inert={!open}
        data-open={open}
        className="dt-surface absolute right-0 top-9 z-40 w-64 max-w-[calc(100vw-4.5rem)]"
      >
        <div className="dt-dialog-card max-h-[calc(100dvh-4rem)] origin-top-right overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--card)] p-1 text-[12px] shadow-md dark:bg-[var(--popover)]">
          {visibleGroups.map(([key, heading, items], index) => (
            <div key={key} className={items.every(item => item.mobileOnly) ? "md:hidden" : undefined}>
              {index > 0 && <div className="mx-1.5 my-1 h-px bg-[var(--border)]" aria-hidden />}
              <p className="px-2.5 pb-0.5 pt-1.5 text-[10.5px] font-medium text-[var(--muted-foreground)]">
                {heading}
              </p>
              {items.map(item => (
                <MenuItem
                  key={item.key}
                  icon={item.icon}
                  label={item.label}
                  hint={item.hint}
                  active={item.active}
                  spinning={item.spinning}
                  disabled={item.disabled}
                  mobileOnly={item.mobileOnly}
                  onClick={() => {
                    // A toggle stays open so the learner sees it flip.
                    if (item.active === undefined) closeAndFocus();
                    item.onSelect();
                  }}
                />
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

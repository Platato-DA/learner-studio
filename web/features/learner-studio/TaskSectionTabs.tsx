"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslation } from "react-i18next";

import { studioHref, studioWorkspace } from "@/components/layout/studio-navigation";
import { activeWorkspaceId } from "@/lib/workspace-scope";

export const TASK_SECTION_TABS = [
  { id: "tasks", href: "/tasks", label: "Tasks" },
  { id: "kanban", href: "/kanban", label: "Task Board" },
  { id: "practice", href: "/learning/practice", label: "Practice" },
] as const;

export type TaskSectionTabId = (typeof TASK_SECTION_TABS)[number]["id"];

/** The board is account-wide; ``from_tasks`` carries the workspace context without changing that. */
export function taskSectionHref(href: string, workspace: string): string {
  if (href === "/kanban") {
    return workspace ? `/kanban?from_tasks=${encodeURIComponent(workspace)}` : href;
  }
  return studioHref(href, workspace);
}

export function TaskSectionTabs({ active, className = "" }: {
  active: TaskSectionTabId;
  className?: string;
}) {
  const { t } = useTranslation();
  const workspace = studioWorkspace(useSearchParams()) || activeWorkspaceId();

  return (
    <nav aria-label={t("Tasks")} data-task-section-tabs className={`flex flex-wrap gap-2 ${className}`}>
      {TASK_SECTION_TABS.map((tab) => (
        <Link
          key={tab.id}
          href={taskSectionHref(tab.href, workspace)}
          className="studio-pill motion-press"
          aria-current={active === tab.id ? "page" : undefined}
        >
          {t(tab.label)}
        </Link>
      ))}
    </nav>
  );
}

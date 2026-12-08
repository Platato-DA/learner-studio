"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { BookOpen, CalendarCheck, Ellipsis, ListTodo } from "lucide-react";
import type { MouseEvent } from "react";
import { useTranslation } from "react-i18next";

import { activeStudioDrawerEntry } from "@/components/sidebar/nav-entries";
import {
  isStudioTabActive,
  STUDIO_NAV_LINKS,
  studioActiveTab,
  studioHref,
  studioWorkspace,
  type StudioNavOwner,
} from "./studio-navigation";

const tabIcons: Record<Exclude<StudioNavOwner, "more">, typeof CalendarCheck> = {
  today: CalendarCheck,
  courses: BookOpen,
  tasks: ListTodo,
};

interface MobileTabsProps {
  onOpen?: (event: MouseEvent<HTMLButtonElement>) => void;
  drawerOpen?: boolean;
}

export default function MobileTabs({ onOpen, drawerOpen = false }: MobileTabsProps) {
  const path = usePathname() ?? "";
  const query = useSearchParams();
  const { t } = useTranslation();
  const workspace = studioWorkspace(query);
  if (path === "/studio/setup") return null;

  const current = studioActiveTab(path);
  const drawerEntry = activeStudioDrawerEntry(path);
  const tabs = STUDIO_NAV_LINKS.map(({ id, href, label }) => ({
    href,
    label,
    Icon: tabIcons[id],
    active: isStudioTabActive(id, current),
  }));

  return (
    <nav aria-label={t("Main sections")} className="studio-mobile-tabs shrink-0 border-t border-[var(--studio-border)] bg-[var(--studio-surface)] pb-[env(safe-area-inset-bottom)]">
      {tabs.map(({ href, label, Icon, active }) => (
        <Link
          key={label}
          href={studioHref(href, workspace)}
          aria-current={active ? "page" : undefined}
          className={`motion-press flex min-h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 px-1.5 py-1 text-center text-[11px] leading-tight focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--studio-accent)] ${active ? "font-semibold text-[var(--studio-ink)]" : "text-[var(--studio-muted)]"}`}
        >
          <Icon size={19} strokeWidth={active ? 2.2 : 1.7} aria-hidden />
          {t(label)}
        </Link>
      ))}
      {true ? (
        <button
          type="button"
          onClick={onOpen ?? (() => undefined)}
          aria-haspopup="dialog"
          aria-expanded={drawerOpen}
          aria-controls="app-navigation"
          aria-current={current === "more" && (!drawerOpen || !drawerEntry) ? "page" : undefined}
          className={`motion-press flex min-h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 px-1.5 py-1 text-center text-[11px] leading-tight focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--studio-accent)] ${current === "more" ? "font-semibold text-[var(--studio-ink)]" : "text-[var(--studio-muted)]"}`}
        >
          <Ellipsis size={19} strokeWidth={current === "more" ? 2.2 : 1.7} aria-hidden />
          {t("More")}
        </button>
      ) : null}
    </nav>
  );
}

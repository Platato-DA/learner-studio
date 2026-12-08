"use client";

import type { MouseEvent, Ref } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Ellipsis, FlaskConical, Moon, Sun } from "lucide-react";
import { useTranslation } from "react-i18next";

import { BrandMark } from "@/components/common/LearnerBrand";
import { activeStudioDrawerEntry, STUDIO_DRAWER_NAV_ENTRIES, type StudioDrawerNavEntry } from "@/components/sidebar/nav-entries";
import { useAppShell } from "@/context/AppShellContext";
import { isDarkTheme, resolveToggledTheme } from "@/lib/theme";
import { updateUiPreference } from "@/context/ui-preferences";
import {
  isStudioTabActive,
  STUDIO_NAV_LINKS,
  studioActiveTab,
  studioHref,
  studioWorkspace,
} from "./studio-navigation";

interface StudioNavigationProps {
  open: boolean;
  onOpen: (event: MouseEvent<HTMLButtonElement>) => void;
  opener: Ref<HTMLButtonElement>;
}

function drawerLabel(entry: StudioDrawerNavEntry, language: string | undefined): string {
  return language?.toLowerCase().startsWith("zh") ? entry.label.zh : entry.label.en;
}

export default function StudioNavigation({ open, onOpen, opener }: StudioNavigationProps) {
  const { t } = useTranslation();
  const path = usePathname() ?? "";
  const query = useSearchParams();
  const workspace = studioWorkspace(query);
  const current = studioActiveTab(path);
  const drawerEntry = activeStudioDrawerEntry(path);
  const setup = path === "/studio/setup";
  const { theme } = useAppShell();
  const dark = isDarkTheme(theme);
  const themeLabel = dark ? t("Switch to light mode") : t("Switch to dark mode");

  return (
    <header className="studio-topbar">
      <div className="studio-topbar-inner">
        <div className="w-fit min-w-0 text-[var(--studio-ink)]">
          <BrandMark className="h-7 w-7 shrink-0" />
        </div>

        <nav className="studio-desktop-tabs" aria-label={t("Study navigation")}>
          {!setup && STUDIO_NAV_LINKS.map(({ id, href, label }) => (
            <Link
              key={id}
              href={studioHref(href, workspace)}
              className="studio-pill motion-press"
              aria-current={isStudioTabActive(id, current) ? "page" : undefined}
            >
              {t(label)}
            </Link>
          ))}
          {!setup ? (
            <button
              type="button"
              className="studio-pill motion-press"
              ref={opener}
              onClick={onOpen}
              aria-haspopup="dialog"
              aria-expanded={open}
              aria-controls="app-navigation"
              aria-current={current === "more" && (!open || !drawerEntry) ? "page" : undefined}
            >
              <Ellipsis size={15} aria-hidden />
              {t("More")}
            </button>
          ) : null}
        </nav>

        <div className="studio-header-actions">
          {!setup && path !== "/studio" ? (
            <Link href={studioHref("/studio?examples=1", workspace)} className="studio-header-action motion-press" aria-label={t("Example spaces")}>
              <FlaskConical size={16} aria-hidden />
              <span className="studio-header-label">{t("Examples")}</span>
            </Link>
          ) : null}
          <button type="button" className="studio-header-action motion-press" aria-label={themeLabel} onClick={() => {
            const nextTheme = resolveToggledTheme(theme);
            void updateUiPreference("theme", nextTheme, theme, {
              keepLocalOnUnauthorized: true,
            }).catch(() => undefined);
          }}>
            {dark ? <Sun size={18} aria-hidden /> : <Moon size={17} aria-hidden />}
          </button>

        </div>
      </div>
    </header>
  );
}

export function StudioDrawerLinks({ close }: { close: () => void }) {
  const { i18n } = useTranslation();
  const path = usePathname() ?? "";
  const query = useSearchParams();
  const workspace = studioWorkspace(query);
  const active = activeStudioDrawerEntry(path);

  function closeOnNavigation(event: MouseEvent<HTMLAnchorElement>) {
    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) close();
  }

  return (
    <div className="studio-drawer-routes">
      {STUDIO_DRAWER_NAV_ENTRIES.map((entry) => {
        const Icon = entry.icon;
        return (
          <Link
            key={entry.id}
            href={studioHref(entry.href, workspace)}
            className="studio-drawer-link"
            data-nav-entry={entry.id}
            aria-current={active === entry.id ? "page" : undefined}
            onClick={closeOnNavigation}
          >
            <Icon size={16} aria-hidden />
            {drawerLabel(entry, i18n?.language)}
          </Link>
        );
      })}
    </div>
  );
}

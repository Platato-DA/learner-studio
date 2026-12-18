import { fireEvent, render, within } from "@testing-library/react";
import fc from "fast-check";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import SettingsNav from "@/components/settings/SettingsNav";
import { SETTINGS_PAGE_GROUPS, allSettingsPages, settingsPageLabel, visibleSettingsPages } from "@/features/settings/navigation/settings-pages";
import { resolveSettingsKey } from "@/features/settings/navigation/settings-nav";
import en from "@/locales/en/app.json";
import zh from "@/locales/zh/app.json";

const current = vi.hoisted(() => ({
  pathname: "/settings/general", language: "en" as "en" | "zh",
  access: { resolved: true, hideAdminOnly: false, showLearnerOnly: true, showGuardianOnly: false },
}));
vi.mock("next/navigation", () => ({ usePathname: () => current.pathname }));
vi.mock("next/link", () => ({ default: ({ scroll: _scroll, ...props }: ComponentProps<"a"> & { scroll?: boolean }) => <a {...props} /> }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({
  i18n: { language: current.language },
  t: (key: string) => ((current.language === "en" ? en : zh) as Record<string, string>)[key] ?? key,
}) }));
vi.mock("@/features/settings/navigation/SettingsAccessProvider", () => ({ useSettingsAccess: () => current.access }));
vi.mock("@/shared/ui/Tooltip", () => ({ default: ({ children }: { children: ReactNode }) => <>{children}</> }));

afterEach(() => { vi.unstubAllEnvs(); });

const keys = allSettingsPages().map(page => page.key);
const routes = fc.constantFrom("catalog", "models", "providers", "interface", "data", ...keys);
const glossary = /\b(?:temperature|top_p|embedding|rerank|mcp|run_id)\b/i;

it.each([false, true])("P0-04/P1-19/P1-20/P3-02 keep accessible settings searchable, open the right family and use learner terms in both languages (setup v1=%s)", enabled => {
  vi.stubEnv("NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1", enabled ? "1" : "0");
  const models = SETTINGS_PAGE_GROUPS.find(group => group.key === "models-connections")!;
  const disclosures = SETTINGS_PAGE_GROUPS.filter(group => !enabled || group !== models);
  fc.assert(fc.property(routes, fc.boolean(), fc.boolean(), fc.boolean(), (route, hideAdminOnly, showLearnerOnly, showGuardianOnly) => {
    current.access = { resolved: true, hideAdminOnly, showLearnerOnly, showGuardianOnly };
    current.pathname = "/settings/" + route;
    const key = resolveSettingsKey(route);
    const inModels = enabled && models.keys.includes(key);
    const pages = visibleSettingsPages(current.access).filter(page =>
      !enabled || page.key === "model-setup" || !models.keys.includes(page.key)
    );
    const selected = pages.find(page => page.key === (inModels ? "model-setup" : key));
    for (const language of ["en", "zh"] as const) {
      current.language = language;
      const surface = render(<SettingsNav />);
      try {
        const nav = within(surface.container).getByRole("navigation");
        const groups = within(nav).getAllByRole("button");
        expect(groups.map(button => button.textContent)).toEqual(disclosures.map(group => group.label[language]));
        expect(groups).toHaveLength(enabled ? 4 : 5);
        expect(groups.filter(button => button.getAttribute("aria-expanded") === "true")).toHaveLength(selected && !inModels ? 1 : 0);
        for (const group of groups) if (group.getAttribute("aria-expanded") === "false") fireEvent.click(group);
        const links = within(nav).getAllByRole("link");
        const linksByPath = new Map(links.map(link => [link.getAttribute("href"), link]));
        expect(linksByPath.size).toBe(links.length);
        expect([...linksByPath.keys()].sort()).toEqual(pages.map(page => "/settings/" + page.key).sort());
        for (const page of pages) {
          const link = linksByPath.get("/settings/" + page.key)!;
          expect(link).toHaveAccessibleName(settingsPageLabel(page.key, page.label)[language]);
          expect(link.textContent).not.toMatch(glossary);
        }
        expect(nav.querySelectorAll("[aria-current]")).toHaveLength(selected ? 1 : 0);
        if (selected) expect(linksByPath.get("/settings/" + selected.key)).toHaveAttribute(
          "aria-current", selected.key === key ? "page" : "location"
        );
        expect(linksByPath.has("/memory")).toBe(false);
        const input = within(nav).getByRole("textbox");
        fireEvent.change(input, { target: { value: language === "en" ? "progress" : "学习进度" } });
        const progress = within(nav).getAllByRole("link").filter(link => link.getAttribute("href") === "/settings/progress");
        expect(progress).toHaveLength(1);
        fireEvent.change(input, { target: { value: "embedding" } });
        const found = within(nav).getByRole("link", { name: language === "en" ? "Knowledge retrieval models" : "知识检索模型" });
        expect(found).toHaveAttribute("href", "/settings/embedding");
      } finally { surface.unmount(); }
    }
  }), { numRuns: 20 });
}, 20_000);

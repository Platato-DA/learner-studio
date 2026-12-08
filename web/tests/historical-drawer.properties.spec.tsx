import { fireEvent, render, within } from "@testing-library/react";
import fc from "fast-check";
import type { ComponentProps } from "react";
import { expect, it, vi } from "vitest";

import AppShell from "@/components/layout/AppShell";
import NotFound from "@/app/not-found";
import { SidebarShell } from "@/components/sidebar/SidebarShell";
import { StudyWorkflowLinks } from "@/features/learner-studio/StudyWorkflowLinks";
import { TaskSectionTabs } from "@/features/learner-studio/TaskSectionTabs";
import en from "@/locales/en/app.json";
import zh from "@/locales/zh/app.json";

const state = vi.hoisted(() => ({
  pathname: "/tasks",
  search: "",
  language: "en" as "en" | "zh",
  version: "1.2.3",
  update: false,
  failed: false,
}));
function translate(key: string, args?: { version: string }) {
  const dict: Record<string, string> = state.language === "zh" ? zh : en;
  return (dict[key] ?? key).replace("{{version}}", args?.version ?? "");
}
vi.mock("next/navigation", () => ({
  usePathname: () => state.pathname,
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(state.search),
}));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ i18n: { language: state.language }, t: translate }) }));
vi.mock("@/context/AppShellContext", () => ({ useAppShell: () => ({ theme: "snow" }) }));
vi.mock("@/hooks/useAuthStatus", () => ({ useAuthStatus: () => ({ learningPolicy: null }) }));
vi.mock("@/hooks/useChatWorkspaces", () => ({ useChatWorkspaces: () => ({ workspaces: [], error: "" }) }));
vi.mock("@/lib/app-update", () => ({
  fetchAppUpdateStatus: vi.fn().mockResolvedValue(undefined),
  subscribeAppUpdateStatus: (notify: (value: unknown) => void) => {
    notify({ status: { current_version: state.version, check_enabled: false, update_available: state.update }, error: state.failed ? "offline" : "" });
    return () => {};
  },
}));

const word = fc.stringMatching(/^[a-zA-Z0-9_-]{1,12}$/);
const routes = [
  ["/tasks", "Tasks"], ["/kanban", "Tasks"], ["/learning/practice", "Tasks"],
  ["/studio/plan", "More"], ["/studio/review", "More"], ["/studio/methods", "More"],
  ["/learning/today", "Today’s learning"],
] as const;
const origin = "http://localhost";
const target = (node: Element) => new URL(node.getAttribute("href")!, origin);

it("P1-03/P1-05/P1-19/P2-15/P3-01/P3-05 keep seven unique student links, one owner, a working example destination and a named version status", () => {
  fc.assert(fc.property(fc.constantFrom(...routes), word, word, fc.boolean(), fc.integer({ min: 1, max: 999 }), fc.boolean(), fc.boolean(),
    ([prefix, owner], workspace, tail, nested, patch, update, failed) => {
      state.pathname = nested ? prefix + "/" + tail : prefix;
      state.search = new URLSearchParams({ dt_workspace: workspace, q: tail }).toString();
      state.version = "1.5." + patch;
      state.update = update;
      state.failed = failed;
      for (const language of ["en", "zh"] as const) {
        state.language = language;
        const surface = render(<AppShell sidebar={<SidebarShell />}><p>Study material</p></AppShell>);
        try {
          const ui = within(surface.container);
          for (const navName of ["Study navigation", "Main sections"]) {
            const nav = ui.getByRole("navigation", { name: translate(navName) });
            const current = nav.querySelectorAll('[aria-current="page"]');
            expect(current).toHaveLength(1);
            expect(current[0]).toHaveTextContent(translate(owner));
            const home = Array.from(nav.querySelectorAll("a")).filter(link => target(link).pathname === "/studio");
            expect(home).toHaveLength(1);
            expect(target(home[0]).searchParams.get("dt_workspace")).toBe(workspace);
          }
          expect(ui.getByRole("img", { name: "learner studio" }).closest("a")).toBeNull();
          const examples = target(ui.getByRole("link", { name: translate("Example spaces") }));
          expect([examples.pathname, examples.searchParams.get("examples"), examples.searchParams.get("dt_workspace"), examples.hash]).toEqual(["/studio", "1", workspace, ""]);
          fireEvent.click(ui.getAllByRole("button", { name: translate("More") })[0]);
          const drawer = within(ui.getByRole("dialog"));
          const links = drawer.getAllByRole("link");
          const paths = links.map(link => target(link).pathname);
          expect(new Set(paths).size).toBe(links.length);
          expect(paths).toHaveLength(7);
          expect(paths).not.toContain("/memory");
          expect(paths).not.toContain("/avatar-preview");
          expect(links.every(link => target(link).searchParams.get("dt_workspace") === workspace)).toBe(true);
          const status = drawer.getByRole("status");
          expect(status).toHaveTextContent("v" + state.version);
          const message = failed ? "Status check failed" : update ? "Update available" : "Version checks are disabled.";
          expect(status.getAttribute("aria-label")).toContain(translate(message));
          expect(status.getAttribute("aria-label")).toContain(state.version);
        } finally { surface.unmount(); }
      }
    }), { numRuns: 24 });
});

it("P1-04/P1-05 distinguish practice from planning at both navigation levels for every task family", () => {
  fc.assert(fc.property(word, fc.constantFrom("dt_workspace", "workspace", "from_tasks"), (workspace, field) => {
    state.search = new URLSearchParams({ [field]: workspace }).toString();
    for (const language of ["zh", "en"] as const) {
      state.language = language;
      for (const id of ["plan", "review", "methods"] as const) {
        const surface = render(<StudyWorkflowLinks active={id} workspace={workspace} />);
        try {
          const links = within(surface.container).getAllByRole("link");
          expect(links.map(link => target(link).pathname)).toEqual(["/studio/plan", "/studio/review", "/studio/methods"]);
          expect(links[0]).toHaveAccessibleName(language === "en" ? "Plan" : "计划");
          const current = links.filter(link => link.getAttribute("data-active") === "true");
          expect(current).toHaveLength(1);
          expect(target(current[0]).pathname).toBe("/studio/" + id);
          expect(links.every(link => link.getAttribute("aria-current") !== "page")).toBe(true);
          expect(links.every(link => target(link).searchParams.get("dt_workspace") === workspace)).toBe(true);
        } finally { surface.unmount(); }
      }
      for (const [id, path] of [["tasks", "/tasks"], ["kanban", "/kanban"], ["practice", "/learning/practice"]] as const) {
        const surface = render(<TaskSectionTabs active={id} />);
        try {
          const links = within(surface.container).getAllByRole("link");
          expect(links.map(link => target(link).pathname)).toEqual(["/tasks", "/kanban", "/learning/practice"]);
          const current = links.filter(link => link.getAttribute("data-active") === "true");
          expect(current).toHaveLength(1);
          expect(target(current[0]).pathname).toBe(path);
          expect(links.every(link => link.getAttribute("aria-current") !== "page")).toBe(true);
          expect(links[2]).toHaveAccessibleName(translate("Practice"));
          expect(links[2].textContent).not.toMatch(/计划|plan/i);
          for (const link of links) expect(target(link).searchParams.get(target(link).pathname === "/kanban" ? "from_tasks" : "dt_workspace")).toBe(workspace);
        } finally { surface.unmount(); }
      }
    }
  }), { numRuns: 12 });
});

it("P2-09/P2-16 give an absent student bookmark two named recovery destinations in either language", () => {
  fc.assert(fc.property(word, fc.constantFrom("history", "avatar-preview"), (workspace, route) => {
    window.history.replaceState({}, "", "/" + route + "?dt_workspace=" + workspace + "#saved");
    for (const language of ["en", "zh"] as const) {
      state.language = language;
      const surface = render(<NotFound />);
      try {
        const ui = within(surface.container);
        expect(ui.getByRole("heading", { level: 1 })).toHaveTextContent(translate("We could not find this page"));
        const links = ui.getAllByRole("link");
        expect(links.map(link => target(link).pathname)).toEqual(["/studio", "/courses"]);
        expect(new Set(links.map(link => link.textContent)).size).toBe(2);
      } finally { surface.unmount(); }
    }
  }), { numRuns: 12 });
});

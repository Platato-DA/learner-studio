import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import Link from "next/link";

import AppShell from "@/components/layout/AppShell";
import { SidebarShell } from "@/components/sidebar/SidebarShell";
import { getStoredTheme, setTheme } from "@/lib/theme";
import messages from "@/locales/en/app.json";

const fixture = vi.hoisted(() => ({
  pathname: "/studio",
  search: "",
  surfaces: null as string[] | null,
  setTheme: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => fixture.pathname,
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(fixture.search),
}));
vi.mock("next/link", () => ({
  default: (props: ComponentProps<"a">) => <a {...props} />,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ i18n: { language: "en" }, t: (key: string) => (messages as Record<string, string>)[key] ?? key }),
}));
vi.mock("@/hooks/useAuthStatus", () => ({
  useAuthStatus: () => ({ learningPolicy: fixture.surfaces ? { allowedSurfaces: fixture.surfaces } : null }),
}));
vi.mock("@/context/AppShellContext", () => ({
  useAppShell: () => ({ theme: "snow", setTheme: fixture.setTheme }),
}));
vi.mock("@/hooks/useChatWorkspaces", () => ({ useChatWorkspaces: () => ({ workspaces: [], error: "" }) }));
vi.mock("@/lib/app-update", () => ({
  fetchAppUpdateStatus: vi.fn().mockResolvedValue(undefined),
  subscribeAppUpdateStatus: (listener: (value: unknown) => void) => {
    listener({ status: { current_version: "0.9.0b1", check_enabled: false }, error: "" });
    return () => {};
  },
}));

beforeEach(() => {
  fixture.pathname = "/studio";
  fixture.search = "";
  fixture.surfaces = null;
  fixture.setTheme.mockClear();
});

function shell(children = <button type="button">Read source</button>) {
  return (
    <AppShell sidebar={<nav><Link href="/knowledge-bases">Materials</Link><Link href="/notebooks">Notes</Link></nav>}>
      {children}
    </AppShell>
  );
}

it("keeps closed tools out of the focus order, contains focus and restores it on Escape", () => {
  render(shell());
  const opener = screen.getAllByRole("button", { name: "Open navigation" })[0];
  opener.focus();
  const drawerElement = document.getElementById("app-navigation");
  expect(drawerElement).toHaveAttribute("inert");
  expect(drawerElement).toHaveAttribute("hidden");
  expect(screen.queryByText("Materials")).not.toBeInTheDocument();

  fireEvent.click(opener);
  const drawer = screen.getByRole("dialog", { name: "My studio" });
  const closer = within(drawer).getByRole("button", { name: "Close navigation" });
  expect(closer).toHaveFocus();
  expect(document.getElementById("main-content")).toHaveAttribute("inert");
  const lastLink = within(drawer).getByRole("link", { name: "Notes" });
  lastLink.focus();
  fireEvent.keyDown(window, { key: "Tab" });
  expect(closer).toHaveFocus();
  fireEvent.keyDown(window, { key: "Tab", shiftKey: true });
  expect(lastLink).toHaveFocus();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(opener).toHaveFocus();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.getElementById("main-content")).not.toHaveAttribute("inert");
});

it("uses today, courses and tasks consistently across desktop and mobile", async () => {
  fixture.pathname = "/courses/logic";
  fixture.search = "dt_workspace=recovered";
  render(shell());

  const desktop = within(screen.getByRole("navigation", { name: "Study navigation" }));
  const labels = ["Today’s learning", "Courses", "Tasks"];
  const desktopLinks = desktop.getAllByRole("link");
  expect(desktopLinks.map(link => link.textContent)).toEqual(labels);
  expect(desktopLinks.filter(link => link.getAttribute("aria-current") === "page")).toHaveLength(1);
  expect(desktop.getByRole("link", { name: "Courses" })).toHaveAttribute("aria-current", "page");
  expect(desktop.getByRole("link", { name: "Today’s learning" })).toHaveAttribute("href", "/studio?dt_workspace=recovered");
  expect(desktop.getByRole("link", { name: "Courses" })).toHaveAttribute("href", "/courses?dt_workspace=recovered");
  expect(desktop.getByRole("link", { name: "Tasks" })).toHaveAttribute("href", "/tasks?dt_workspace=recovered");
  expect(screen.getByRole("link", { name: "Example spaces" })).toHaveAttribute("href", "/studio?examples=1&dt_workspace=recovered");
  expect(screen.getByRole("img", { name: "learner studio" }).closest("a")).toBeNull();

  const mobile = within(screen.getByRole("navigation", { name: "Main sections" }));
  const mobileLinks = mobile.getAllByRole("link");
  expect(mobileLinks.map(link => link.textContent)).toEqual(labels);
  expect(mobileLinks.filter(link => link.getAttribute("aria-current") === "page")).toHaveLength(1);
  expect(mobile.getByRole("link", { name: "Courses" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main-content");

  const requests: Array<{ url: string; body: string }> = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    requests.push({ url: String(input), body: String(init?.body ?? "") });
    return new Response("{}", { status: 200 });
  }));
  try {
    setTheme("snow");
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
    expect(getStoredTheme()).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    await waitFor(() => expect(requests.some(request => request.url.includes("/api/settings/ui"))).toBe(true));
    const write = requests.find(request => request.url.includes("/api/settings/ui"));
    expect(JSON.parse(write?.body ?? "{}")).toEqual({ theme: "dark" });
  } finally {
    vi.unstubAllGlobals();
  }
});

it("marks exactly one primary tab on secondary task and studio routes", () => {
  for (const [pathname, current] of [
    ["/kanban", "Tasks"],
    ["/learning/practice", "Tasks"],
    ["/studio/plan", "More"],
    ["/studio/review", "More"],
  ] as const) {
    fixture.pathname = pathname;
    const view = render(shell());
    for (const name of ["Study navigation", "Main sections"]) {
      const nav = within(screen.getByRole("navigation", { name }));
      const currentNodes = Array.from(nav.getAllByRole("link")).concat(Array.from(nav.getAllByRole("button")));
      expect(currentNodes.filter(node => node.getAttribute("aria-current") === "page")).toHaveLength(1);
      const owner = current === "More"
        ? nav.getByRole("button", { name: "Open navigation" })
        : nav.getByRole("link", { name: current });
      expect(owner).toHaveAttribute("aria-current", "page");
    }
    view.unmount();
  }
});

it("keeps the drawer to seven unique static entries and closes it on route changes", () => {
  const view = render(shell());
  fireEvent.click(screen.getAllByRole("button", { name: "Open navigation" })[0]);
  const drawerElement = screen.getByRole("dialog", { name: "My studio" });
  const drawer = within(drawerElement);
  const entries = [...drawerElement.querySelectorAll<HTMLAnchorElement>("[data-nav-entry]")];
  expect(entries.map(link => link.dataset.navEntry)).toEqual([
    "plan-review",
    "personalized-learning",
    "knowledge-hub",
    "learning-records",
    "extensions",
    "settings",
    "help",
  ]);
  expect(new Set(entries.map(link => link.getAttribute("href"))).size).toBe(entries.length);
  expect(entries.map(link => link.textContent)).toEqual([
    "Plan & review",
    "Personalized learning",
    "Knowledge hub",
    "Learning records",
    "Extensions",
    "Settings",
    "Help",
  ]);
  expect(drawer.getByRole("link", { name: "Plan & review" })).toHaveAttribute("href", "/studio/plan");
  expect(drawer.getByRole("link", { name: "Help" })).toHaveAttribute("href", "/settings/about");
  expect(drawer.queryByRole("link", { name: "Advanced" })).toBeNull();
  expect(drawer.queryByRole("link", { name: "Setup guide" })).toBeNull();
  expect(drawer.queryByRole("button", { name: /Use .*navigation/ })).toBeNull();
  expect(drawer.getByRole("link", { name: "Notes" })).toHaveAttribute("href", "/notebooks");

  fixture.pathname = "/notebooks";
  view.rerender(shell(<button type="button">Notes page</button>));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.getElementById("main-content")).not.toHaveAttribute("inert");
});

it("keeps every link in the real drawer unique, including its version footer", () => {
  render(<AppShell sidebar={<SidebarShell />}><button type="button">Read source</button></AppShell>);
  fireEvent.click(screen.getAllByRole("button", { name: "Open navigation" })[0]);
  const drawer = within(screen.getByRole("dialog", { name: "My studio" }));
  const paths = drawer.getAllByRole("link").map(link => new URL(link.getAttribute("href")!, "http://localhost").pathname);
  expect(paths).toHaveLength(7);
  expect(new Set(paths).size).toBe(7);
  expect(paths).not.toContain("/co-writer");
  expect(drawer.getByRole("link", { name: "Help" })).toHaveAttribute("href", "/settings/about");
  expect(drawer.getByRole("status")).toHaveTextContent("v0.9.0b1");
});

it("keeps the same primary sections for restricted surfaces and leaves setup free of unrelated actions", () => {
  fixture.pathname = "/learning/reading";
  fixture.surfaces = ["reading"];
  const view = render(shell());
  const desktop = within(screen.getByRole("navigation", { name: "Study navigation" }));
  expect(desktop.getAllByRole("link").map(link => link.textContent)).toEqual(["Today’s learning", "Courses", "Tasks"]);
  expect(desktop.getAllByRole("link").every(link => link.getAttribute("aria-current") !== "page")).toBe(true);

  fixture.pathname = "/studio/setup";
  fixture.surfaces = null;
  view.rerender(shell());
  expect(screen.getByRole("img", { name: "learner studio" }).closest("a")).toBeNull();
  expect(screen.queryByRole("navigation", { name: "Main sections" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Example spaces" })).not.toBeInTheDocument();
});

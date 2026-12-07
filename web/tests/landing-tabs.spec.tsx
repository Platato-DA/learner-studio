import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import MobileTabs from "@/components/layout/MobileTabs";
import { TodayQuickAsk } from "@/components/manual-study/TodayQuickAsk";
import en from "@/locales/en/app.json";

const fixture = vi.hoisted(() => ({
  push: vi.fn(),
  pathname: "/studio",
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      Object.entries(values ?? {}).reduce(
        (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
        (en as Record<string, string>)[key] ?? key,
      ),
    i18n: { language: "en", resolvedLanguage: "en" },
  }),
}));
vi.mock("@/hooks/useAuthStatus", () => ({
  useAuthStatus: () => ({ enabled: false, authenticated: false, readOnly: false, loading: false }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => fixture.pathname,
  useRouter: () => ({ push: fixture.push }),
  useSearchParams: () => new URLSearchParams(),
}));

beforeEach(() => {
  fixture.push.mockReset();
  fixture.pathname = "/studio";
  window.sessionStorage.clear();
});

it("uses today, courses and tasks as the only mobile sections", () => {
  render(<MobileTabs />);
  const links = screen.getAllByRole("link");
  expect(links.map(link => link.textContent)).toEqual(["Today’s learning", "Courses", "Tasks"]);
  expect(links.map(link => link.getAttribute("href"))).toEqual(["/studio", "/courses", "/tasks"]);
  expect(screen.getByRole("link", { name: "Today’s learning" }).getAttribute("aria-current")).toBe("page");
  expect(links.filter(link => link.getAttribute("aria-current") === "page")).toHaveLength(1);
  expect(screen.queryByRole("link", { name: "Study chat" })).not.toBeInTheDocument();
});

it.each([
  ["/courses/logic", "Courses"],
  ["/study-desk/course%3Alogic", "Courses"],
  ["/tasks/task-1", "Tasks"],
  ["/kanban", "Tasks"],
  ["/learning/practice", "Tasks"],
  ["/studio/plan", "More"],
  ["/studio/review", "More"],
  ["/learning/today", "Today’s learning"],
] as const)("marks %s with one owning mobile tab", (pathname, owner) => {
  fixture.pathname = pathname;
  const view = render(<MobileTabs />);
  const nodes = [...screen.getAllByRole("link"), ...screen.getAllByRole("button")];
  expect(nodes.filter(node => node.getAttribute("aria-current") === "page")).toHaveLength(1);
  const ownerNode = owner === "More"
    ? screen.getByRole("button", { name: "Open navigation" })
    : screen.getByRole("link", { name: owner });
  expect(ownerNode.getAttribute("aria-current")).toBe("page");
  view.unmount();
});

it("leaves utility sections without a primary mobile owner", () => {
  fixture.pathname = "/settings/appearance";
  render(<MobileTabs />);
  expect(screen.getAllByRole("link").every(link => link.getAttribute("aria-current") !== "page")).toBe(true);
});

it("hands the first question to the chat composer instead of sending it", async () => {
  render(<TodayQuickAsk />);
  const field = screen.getByRole("textbox", { name: "Ask about your courseware" });
  await userEvent.type(field, "Why is the sky blue?");
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));

  expect(fixture.push).toHaveBeenCalledWith("/chat");
  expect(window.sessionStorage.getItem("deeptutor.pendingPrompt.chat")).toBe("Why is the sky blue?");
});

it("will not send an empty question", () => {
  render(<TodayQuickAsk />);
  expect((screen.getByRole("button", { name: "Ask" }) as HTMLButtonElement).disabled).toBe(true);
});

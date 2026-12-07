import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import CommandPalette, { COMMAND_PALETTE_STATIC_ROUTES } from "@/components/layout/CommandPalette";
import type { StudyCourse } from "@/lib/courses-api";

const fixture = vi.hoisted(() => ({
  push: vi.fn(),
  listCourses: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/studio",
  useRouter: () => ({ push: fixture.push }),
  useSearchParams: () => new URLSearchParams("dt_workspace=study"),
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "en" } }),
}));
vi.mock("@/lib/courses-api", () => ({
  listCourses: fixture.listCourses,
}));

const course = (id: string, name: string) => ({
  id,
  name,
  description: "",
  status: "active",
  kind: "course",
}) as StudyCourse;

beforeEach(() => {
  fixture.push.mockReset();
  fixture.listCourses.mockReset();
  fixture.listCourses.mockResolvedValue([course("logic", "Logic"), course("statistics", "Statistics")]);
  window.history.replaceState(null, "", "/studio?dt_workspace=study");
});

function openWithKeyboard() {
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  return screen.getByRole("dialog");
}

async function settlePaletteRead() {
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 0));
  });
}

it("opens with Ctrl+K as a modal dialog, focuses search, closes with Escape and returns focus", async () => {
  render(<CommandPalette />);
  const invoker = document.createElement("button");
  invoker.textContent = "Invoker";
  document.body.appendChild(invoker);
  invoker.focus();

  const dialog = openWithKeyboard();
  expect(dialog).toHaveAttribute("aria-modal", "true");
  const search = screen.getByRole("combobox", { name: "Search pages, settings, and courses" });
  expect(search).toHaveFocus();
  await waitFor(() => expect(fixture.listCourses).toHaveBeenCalledWith({ workspaceId: "study" }));
  await settlePaletteRead();

  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(invoker).toHaveFocus();
  invoker.remove();
});

it("opens with slash only outside editable controls", async () => {
  render(<><input aria-label="Composer" /><CommandPalette /></>);
  const composer = screen.getByLabelText("Composer");
  composer.focus();
  fireEvent.keyDown(composer, { key: "/" });
  expect(screen.queryByRole("dialog")).toBeNull();

  fireEvent.keyDown(window, { key: "/" });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await settlePaletteRead();
});

it("keeps static settings destinations when courses cannot load", async () => {
  fixture.listCourses.mockRejectedValue(new Error("offline"));
  render(<CommandPalette />);
  openWithKeyboard();

  const options = await screen.findAllByRole("option");
  for (const name of ["Settings", "Models", "Appearance", "About", "Today’s learning", "Courses", "Tasks"]) {
    expect(options.some(option => option.textContent?.startsWith(name))).toBe(true);
  }
  await waitFor(() => expect(fixture.listCourses).toHaveBeenCalled());
  await settlePaletteRead();
});

it("filters entries, supports arrow and Enter navigation, and preserves the workspace", async () => {
  render(<CommandPalette />);
  const dialog = openWithKeyboard();
  expect(await screen.findByRole("option", { name: /Logic/ })).toBeInTheDocument();

  fireEvent.change(screen.getByRole("combobox"), { target: { value: "logic" } });
  expect(screen.queryByRole("option", { name: /Statistics/ })).toBeNull();
  fireEvent.keyDown(dialog, { key: "ArrowDown" });
  fireEvent.keyDown(dialog, { key: "Enter" });
  expect(fixture.push).toHaveBeenCalledWith("/courses/logic?dt_workspace=study");
  expect(screen.queryByRole("dialog")).toBeNull();
  await settlePaletteRead();
});

it("includes the required settings sections in the static route data", () => {
  expect(COMMAND_PALETTE_STATIC_ROUTES.filter(route => route.group === "settings").map(route => route.href)).toEqual([
    "/settings",
    "/settings/llm",
    "/settings/appearance",
    "/settings/about",
  ]);
});

it("traps Tab between the search field and close control", async () => {
  render(<CommandPalette />);
  const dialog = openWithKeyboard();
  const search = screen.getByRole("combobox");
  const close = screen.getByRole("button", { name: "Close" });
  expect(search).toHaveFocus();

  fireEvent.keyDown(dialog, { key: "Tab", shiftKey: true });
  expect(close).toHaveFocus();
  fireEvent.keyDown(dialog, { key: "Tab" });
  expect(search).toHaveFocus();
  await settlePaletteRead();
});

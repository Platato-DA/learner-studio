import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createInstance } from "i18next";
import type { ComponentProps } from "react";
import { I18nextProvider } from "react-i18next";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import LegacyWatchingSession from "@/components/reading/workspace/LegacyWatchingSession";
import { migrateWatchingSession } from "@/lib/session-api";
import english from "@/locales/en/app.json";
import chinese from "@/locales/zh/app.json";

const router = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const fetchResponse = vi.fn<typeof fetch>();
const bookmark = "/learning/watching/lesson%201?dt_workspace=algebra";
const migrated = {
  session_id: "lesson 1", messages: [{ content: "my note" }],
  preferences: { workspace_mode: "immersive_reading", reading_workspace_id: "video notes", workspace_id: "algebra" },
};

beforeEach(() => {
  fetchResponse.mockReset();
  vi.stubGlobal("fetch", fetchResponse);
  window.history.replaceState(null, "", bookmark);
});
afterEach(() => { vi.unstubAllGlobals(); });

async function show(language: "en" | "zh") {
  const i18n = createInstance();
  await i18n.init({
    lng: language, keySeparator: false, fallbackLng: false,
    resources: { en: { translation: english }, zh: { translation: chinese } },
  });
  return render(<I18nextProvider i18n={i18n}><LegacyWatchingSession sessionId="lesson 1" /></I18nextProvider>);
}

it.each([
  ["en", "Viewing session not found.", "Back to Reading"],
  ["zh", "未找到这条观看记录。", "返回阅读"],
] as const)("shows a localized missing bookmark in %s with a link to its Reading workspace", async (language, message, back) => {
  fetchResponse.mockResolvedValue(Response.json({ detail: "private server detail" }, { status: 404 }));
  await show(language);
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(screen.getByRole("link", { name: back })).toHaveAttribute("href", "/learning/reading?dt_workspace=algebra");
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText(/404|private server detail/)).toBeNull();
  expect(router.replace).not.toHaveBeenCalled();
});

it.each([
  ["server", () => Response.json({}, { status: 503 })],
  ["network", () => { throw new TypeError("fetch failed"); }],
] as const)("lets a temporary %s failure retry the original conversation and open Reading", async (_, firstResponse) => {
  fetchResponse.mockImplementationOnce(async () => firstResponse()).mockResolvedValueOnce(Response.json(migrated));
  await show("zh");
  expect(await screen.findByRole("alert")).toHaveTextContent("暂时无法打开这条观看记录，请重试。");
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  await waitFor(() => expect(router.replace).toHaveBeenCalledWith(
    "/learning/reading/video%20notes/sessions/lesson%201?dt_workspace=algebra", { scroll: false },
  ));
  for (const [url, options] of fetchResponse.mock.calls) {
    expect(url).toBe("/api/sessions/lesson%201/migrate-watching?dt_workspace=algebra");
    expect(options).toMatchObject({ method: "POST", credentials: "include" });
  }
  expect(fetchResponse).toHaveBeenCalledTimes(2);
});

it.each([
  [403, "你没有权限打开这段对话。", false],
  [409, "阅读暂时无法打开这个视频，原对话已保留。", true],
] as const)("keeps HTTP %i distinct from a missing conversation", async (status, message, retry) => {
  fetchResponse.mockResolvedValue(Response.json({ detail: "server detail" }, { status }));
  await show("zh");
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(Boolean(screen.queryByRole("button", { name: "重试" }))).toBe(retry);
  expect(screen.getByRole("link", { name: "返回阅读" })).toBeInTheDocument();
});

it("returns an unauthenticated learner to the same bookmark after sign-in", async () => {
  const location = { origin: "http://localhost", pathname: "/learning/watching/lesson%201", search: "?dt_workspace=algebra", hash: "#note", href: "" };
  vi.stubGlobal("window", { location });
  fetchResponse.mockResolvedValue(Response.json({}, { status: 401 }));
  void migrateWatchingSession("lesson 1");
  await vi.waitFor(() => expect(location.href).toBe("/login?" + new URLSearchParams({ next: bookmark + "#note" })));
});

it.each([200, 401, 404])("discards HTTP %i from the previous workspace", async status => {
  let finish!: (response: Response) => void;
  fetchResponse.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const pending = migrateWatchingSession("lesson 1");
  window.history.replaceState(null, "", "/learning/reading?dt_workspace=other");
  finish(Response.json(status === 200 ? migrated : {}, { status }));
  await expect(pending).rejects.toMatchObject({ name: "AbortError" });
});

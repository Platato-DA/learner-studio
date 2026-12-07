// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import React, { useEffect } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  SettingsProvider,
  defaultCatalog,
  useSettings,
  type StoredDraft,
} from "@/features/settings/store/SettingsStore";
import { SettingsToolbar } from "@/components/settings/SettingsToolbar";
import { CodexOAuthCard } from "@/components/settings/CodexOAuthCard";
import { ModelsWorkspace } from "@/components/settings/ModelsWorkspace";
import { UiSettingsProvider } from "@/features/settings/store/UiSettingsProvider";
import { resolveSettingsKey } from "@/features/settings/navigation/settings-nav";

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), theme: vi.fn() }));
vi.mock("@/lib/api", () => ({
  apiUrl: (s: string) => s,
  apiFetch: (...args: unknown[]) => mocks.fetch(...args),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
const t = (key: string) => key;
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t, i18n: { language: "en" } }),
}));
vi.mock("@/lib/theme", () => ({ setTheme: (...args: unknown[]) => mocks.theme(...args) }));
vi.mock("@/context/AppShellContext", () => ({
  useAppShell: () => ({
    codeBlockTheme: "github", codeBlockShowLineNumbers: false, codeBlockWrapLongLines: false,
  }),
}));
vi.mock("@/lib/llm-options", () => ({ invalidateLLMOptionsCache: vi.fn() }));

const oldBackend = { enabled: true, model: "restored-model", effort: "high" };
const effortEndpoint = "/api/settings/providers/openai-codex/models/reasoning-effort";
let settings: ReturnType<typeof useSettings>;
let live: ReturnType<typeof defaultCatalog>;
let stored: StoredDraft | null;
let catalogEditable: boolean;
let liveEffort: string;
const reply = (value: unknown) => ({ ok: true, status: 200, json: async () => value });
const calls = (endpoint: string, method: string) => mocks.fetch.mock.calls.filter(
  ([url, init]) => url === endpoint && (init?.method ?? "GET") === method,
);
function saved(extensions: StoredDraft["extensions"], catalog: StoredDraft["catalog"] = null): StoredDraft {
  return { version: 1, updated_at: "2025-04-10", catalog, extensions };
}

beforeEach(() => {
  live = defaultCatalog();
  live.services.llm = {
    active_profile_id: "account", active_model_id: "model",
    profiles: [{
      id: "account", name: "Study account", binding: "custom", base_url: "https://study.example.invalid",
      api_key: "", api_version: "", models: [{ id: "model", model: "former-model", name: "Study model" }],
    }],
  };
  stored = null;
  catalogEditable = true;
  liveEffort = "low";
  mocks.fetch.mockReset();
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  mocks.fetch.mockImplementation(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url === "/api/settings") return reply({
      ...(catalogEditable ? { catalog: live } : {}),
      ui: { theme: "snow", language: "en", response_language: "en" },
    });
    if (url === "/api/settings/draft") {
      if (method === "PUT") {
        const payload = JSON.parse(String(init?.body));
        stored = saved(payload.extensions, payload.catalog);
      }
      if (method === "DELETE") stored = null;
      return reply({ draft: stored });
    }
    if (url === "/api/settings/apply" && method === "POST") {
      live = stored?.catalog ?? live;
      const old = stored?.extensions["subagent:opencode"];
      stored = old ? saved({ "subagent:opencode": old }) : null;
      return reply({ catalog: live, draft: stored });
    }
    if (url === effortEndpoint && method === "POST") {
      const body = JSON.parse(String(init?.body));
      expect(body.model).toBe("study-model");
      liveEffort = body.reasoning_effort;
    }
    if (url.endsWith("/openai-codex/oauth/status") || url === effortEndpoint) return reply({
      connection: "connected", operation_id: null, operation_state: null, model_count: 1,
      models: [{ model: "study-model", name: "Study model", supported_reasoning_levels: ["low", "high"], reasoning_effort: liveEffort }],
    });
    if (url.startsWith("/api/subagents/")) throw new Error("The retired endpoint was called");
    return reply({});
  });
});

function Capture() {
  const value = useSettings();
  useEffect(() => { settings = value; }, [value]);
  return null;
}
function App({ editor }: { editor?: "models" | "codex" }) {
  return <SettingsProvider><UiSettingsProvider>
    <Capture /><SettingsToolbar />
    {editor === "models" && <ModelsWorkspace page="llm" />}
    {editor === "codex" && <CodexOAuthCard />}
  </UiSettingsProvider></SettingsProvider>;
}
const ready = () => waitFor(() => expect(settings.settingsLoading).toBe(false));

it("persists a supported connection's model ID through Apply and reload after following an old CLI-app bookmark (#1630)", async () => {
  expect(resolveSettingsKey("agent-opencode")).toBe("connections");
  const view = render(<App editor="models" />);
  await ready();
  fireEvent.click(await screen.findByRole("button", { name: /Study account.*Study model/ }));
  const model = screen.getByLabelText("Model ID");
  expect(model).toHaveValue("former-model");
  fireEvent.change(model, { target: { value: "current-model" } });
  await waitFor(() => expect(settings.draftState).toBe("unsaved"));
  expect(live.services.llm.profiles[0].models[0].model).toBe("former-model");
  fireEvent.click(screen.getByRole("button", { name: "Apply changes" }));
  await waitFor(() => expect(settings.draftState).toBe("clean"));
  expect(live.services.llm.profiles[0].models[0].model).toBe("current-model");
  expect(calls("/api/settings/draft", "PUT")).toHaveLength(1);
  expect(calls("/api/settings/apply", "POST")).toHaveLength(1);
  view.unmount();
  render(<App editor="models" />);
  fireEvent.click(await screen.findByRole("button", { name: /Study account.*Study model/ }));
  expect(screen.getByLabelText("Model ID")).toHaveValue("current-model");
});

it("keeps a parked subagent draft across reload without its editor and requires confirmation to discard (#1630)", async () => {
  stored = saved({ "subagent:opencode": oldBackend });
  const view = render(<App />);
  await ready();
  await waitFor(() => expect(settings.unavailableDraft).toBe("only"));
  expect(screen.getByText("This version cannot apply this draft. You can keep or discard it.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Apply changes" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Discard/i }));
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(stored?.extensions).toEqual({ "subagent:opencode": oldBackend });
  expect(calls("/api/settings/draft", "DELETE")).toHaveLength(0);
  view.unmount();
  render(<App />);
  await waitFor(() => expect(settings.draftState).toBe("saved"));
  fireEvent.click(screen.getByRole("button", { name: /Discard/i }));
  fireEvent.click(screen.getByRole("button", { name: "Discard this draft" }));
  await waitFor(() => expect(stored).toBeNull());
  expect(calls("/api/settings/draft", "DELETE")).toHaveLength(1);
  expect(mocks.fetch.mock.calls.some(([url]) => url.startsWith("/api/subagents/"))).toBe(false);
});

it("applies a parked personal Codex model preference off-page, retains the retired draft, and reloads the live model (#1630)", async () => {
  catalogEditable = false;
  stored = saved({ "subagent:opencode": oldBackend, "codex-reasoning": { "study-model": "high" } });
  const view = render(<App />);
  await ready();
  await waitFor(() => expect(settings.unavailableDraft).toBe("mixed"));
  fireEvent.click(screen.getByRole("button", { name: "Apply changes" }));
  await waitFor(() => expect(settings.unavailableDraft).toBe("only"));
  const writes = calls(effortEndpoint, "POST");
  expect(writes).toHaveLength(1);
  expect(JSON.parse(String(writes[0][1].body))).toEqual({ model: "study-model", reasoning_effort: "high" });
  expect(stored?.extensions).toEqual({ "subagent:opencode": oldBackend });
  expect(calls("/api/settings/apply", "POST")).toHaveLength(0);
  expect(mocks.fetch.mock.calls.some(([url]) => url.startsWith("/api/subagents/"))).toBe(false);
  view.unmount();
  render(<App editor="codex" />);
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Study model" })).toHaveValue("high"));
  expect(settings.draftState).toBe("saved");
});

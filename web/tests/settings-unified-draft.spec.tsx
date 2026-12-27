// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import React, { useEffect, useState } from "react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  SettingsProvider,
  defaultCatalog,
  useSettings,
} from "@/features/settings/store/SettingsStore";
import { useStagedSettings } from "@/features/settings/store/useStagedSettings";
import { SettingsToolbar } from "@/components/settings/SettingsToolbar";
import DocumentParsing from "@/features/settings/sections/DocumentParsingSettingsSection";
import { MinerUEngineSettings } from "@/components/settings/MinerUEngineSettings";
import Appearance from "@/features/settings/sections/AppearanceSettingsSection";
import NetworkSettings from "@/features/settings/sections/NetworkSettingsSection";
import { UiSettingsProvider } from "@/features/settings/store/UiSettingsProvider";
import { stageRegistryAction } from "@/lib/provider-registry";

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), theme: vi.fn() }));
vi.mock("@/lib/api", () => ({
  apiUrl: (s: string) => s,
  apiFetch: (...args: unknown[]) => mocks.fetch(...args),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/features/runtime-status", () => ({
  useRuntimeStatus: () => ({}),
  RuntimeHealthCard: () => null,
  TurnCoordinationSettings: () => null,
}));
const t = (key: string, values?: Record<string, unknown>) => key.replace(/{{(.*?)}}/g, (_, name) => String(values?.[name] ?? name));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t, i18n: { language: "en" } }),
}));
vi.mock("@/lib/theme", () => ({
  setTheme: (...args: unknown[]) => mocks.theme(...args),
}));
vi.mock("@/context/AppShellContext", () => ({
  useAppShell: () => ({
    theme: "snow",
    codeBlockTheme: "github",
    codeBlockShowLineNumbers: false,
    codeBlockWrapLongLines: false,
  }),
}));
vi.mock("@/lib/llm-options", () => ({
  invalidateLLMOptionsCache: vi.fn(),
  listLLMOptions: vi.fn(async () => ({ active: null, options: [] })),
}));
let settings: ReturnType<typeof useSettings>;
let live: ReturnType<typeof defaultCatalog>;
let stored: any;
let resources: Record<string, any>;
const reply = (value: unknown, ok = true) => ({
  ok,
  status: ok ? 200 : 422,
  json: async () => value,
});
beforeEach(() => {
  live = defaultCatalog();
  stored = null;
  resources = {
    workspace: { path: "/original" },
    network: { backend_port: 8001, frontend_port: 3782, public_api_base: "" },
    ui: { theme: "snow", language: "en", response_language: "en" },
  };
  mocks.fetch.mockImplementation(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url === "/api/settings")
      return reply({
        catalog: live,
        ui: resources.ui,
      });
    if (url === "/api/settings/draft") {
      if (method === "PUT") stored = JSON.parse(String(init?.body));
      if (method === "DELETE") stored = null;
      return reply({ draft: stored });
    }
    if (url === "/api/settings/apply") {
      live = stored.catalog;
      stored = null;
      return reply({ catalog: live });
    }
    if (url === "/api/settings/ui") {
      if (method === "PUT") Object.assign(resources.ui, JSON.parse(String(init?.body)));
      return reply(resources.ui);
    }
    const key = url.split("/").pop()!;
    if (method === "PUT") resources[key] = JSON.parse(String(init?.body));
    if (key === "network") return reply({ settings: resources.network, auth: {}, effective: {} });
    return reply(resources[key] ?? {});
  });
});
function Capture() {
  const value = useSettings();
  useEffect(() => {
    settings = value;
  }, [value]);
  return null;
}
function Editor({ name }: { name: string }) {
  const [liveValue, setLiveValue] = useState(resources[name]);
  const [draft, edit] = useStagedSettings(name, liveValue, setLiveValue);
  return (
    <input
      aria-label={name}
      value={name === "workspace" ? draft.path : draft.public_api_base}
      onChange={(e) =>
        edit(
          name === "workspace" ? { path: e.target.value } : { ...draft, public_api_base: e.target.value },
        )
      }
    />
  );
}
function App({ page = "workspace" }: { page?: string }) {
  return (
    <SettingsProvider>
      <UiSettingsProvider>
        <Capture />
        <SettingsToolbar />
        {page === "appearance" ? (
          <Appearance />
        ) : page === "ports" ? (
          <NetworkSettings />
        ) : page === "document-parsing" ? (
          <DocumentParsing />
        ) : page === "mineru" ? (
          <MinerUEngineSettings />
        ) : page ? (
          <Editor key={page} name={page} />
        ) : null}
      </UiSettingsProvider>
    </SettingsProvider>
  );
}
async function ready() {
  await waitFor(() => expect(settings.settingsLoading).toBe(false));
}
const writes = (endpoint: string) =>
  mocks.fetch.mock.calls.filter(
    ([url, init]) => url === endpoint && init?.method === "PUT",
  );

it("flags identical ports immediately and refuses both draft and cross-page Apply until corrected", async () => {
  const view = render(<App page="ports" />);
  await ready();
  const frontend = await screen.findByDisplayValue("3782");
  fireEvent.change(frontend, { target: { value: "8001" } });
  const message = "Use different ports for the backend and frontend.";
  expect(screen.getByRole("alert")).toHaveTextContent(message);
  expect(frontend).toHaveAccessibleDescription(message);
  expect(await screen.findByLabelText("Backend port")).toHaveAttribute("aria-invalid", "true");
  await act(async () => { expect(await settings.saveDraft()).toBe(false); });
  await act(() => settings.applyCatalog());
  view.rerender(<App />);
  await act(() => settings.applyCatalog());
  expect(settings.toast).toContain(message);
  expect(writes("/api/settings/draft")).toHaveLength(0);
  expect(writes("/api/settings/network")).toHaveLength(0);
  view.rerender(<App page="ports" />);
  fireEvent.change(await screen.findByLabelText("Backend port"), { target: { value: "8002" } });
  expect(screen.queryByRole("alert")).toBeNull();
  await act(() => settings.applyCatalog());
  expect(resources.network).toMatchObject({ backend_port: 8002, frontend_port: 8001 });
  expect(writes("/api/settings/network")).toHaveLength(1);
});

it("keeps edits across pages, saves a real draft, and applies every page from one toolbar", async () => {
  const view = render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/draft" },
  });
  expect(writes("/api/settings/workspace")).toHaveLength(0);
  view.rerender(<App page="network" />);
  fireEvent.change(screen.getByLabelText("network"), {
    target: { value: "https://proxy.example.test" },
  });
  fireEvent.click(screen.getByText("Save draft"));
  await waitFor(() => expect(settings.draftState).toBe("saved"));
  expect(stored.extensions.workspace.path).toBe("/draft");
  expect(resources.workspace.path).toBe("/original");
  view.rerender(<App />);
  expect(screen.getByLabelText("workspace")).toHaveValue("/draft");
  fireEvent.click(screen.getByText("Apply changes"));
  await waitFor(() => expect(settings.draftState).toBe("clean"));
  expect(resources.workspace.path).toBe("/draft");
  expect(resources.network.public_api_base).toBe("https://proxy.example.test");
  expect(stored).toBeNull();
});

it("restores a stored draft on remount, and Discard restores the live value without a write", async () => {
  const view = render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/draft" },
  });
  await act(() => settings.saveDraft());
  view.unmount();
  render(<App />);
  await ready();
  await waitFor(() =>
    expect(screen.getByLabelText("workspace")).toHaveValue("/draft"),
  );
  fireEvent.click(screen.getByRole("button", { name: /^Discard$/ }));
  expect(screen.getByRole("alertdialog", { name: "Discard your changes?" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(screen.getByLabelText("workspace")).toHaveValue("/draft");
  expect(stored).not.toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^Discard$/ }));
  fireEvent.click(screen.getByRole("button", { name: "Discard this draft" }));
  await waitFor(() => expect(settings.draftState).toBe("clean"));
  expect(screen.getByLabelText("workspace")).toHaveValue("/original");
  expect(writes("/api/settings/workspace")).toHaveLength(0);
});

it("keeps failed changes pending and allows retry", async () => {
  render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/invalid" },
  });
  const implementation = mocks.fetch.getMockImplementation()!;
  mocks.fetch.mockImplementation((url, init) =>
    url === "/api/settings/workspace"
      ? reply({ detail: "Invalid folder" }, false)
      : implementation(url, init),
  );
  await act(() => settings.applyCatalog());
  expect(settings.draftState).toBe("unsaved");
  expect(screen.getByLabelText("workspace")).toHaveValue("/invalid");
  expect(settings.toast).toContain("Could not apply");
  mocks.fetch.mockImplementation(implementation);
  await act(() => settings.applyCatalog());
  expect(settings.draftState).toBe("clean");
});

it.each(["/api/settings/draft", "/api/settings/apply"])("shows a denied %s write without losing the editable draft", async endpoint => {
  live.services.llm.profiles.push({ id: "saved", name: "Saved profile", binding: "custom", base_url: "", api_key: "", api_version: "", models: [] });
  render(<App page="" />);
  await ready();
  await act(async () => settings.mutateCatalog(next => {
    next.services.llm.profiles[0].name = "Retained draft";
  }));
  const original = mocks.fetch.getMockImplementation()!;
  mocks.fetch.mockImplementation((url, init) => url === endpoint && init?.method !== "GET"
    ? { ...reply({ detail: "Check the service account write permissions; your draft was retained." }, false), status: 503 }
    : original(url, init));
  await act(() => settings.applyCatalog());
  expect(settings.toast).toContain("service account write permissions");
  expect(settings.draft.services.llm.profiles[0].name).toBe("Retained draft");
  expect(live.services.llm.profiles[0].name).not.toBe("Retained draft");
  mocks.fetch.mockImplementation(original);
  await act(() => settings.applyCatalog());
  expect(settings.draftState).toBe("clean");
  expect(live.services.llm.profiles[0].name).toBe("Retained draft");
});

it("applies language, appearance, and code-block preferences immediately without entering the draft", async () => {
  render(<App page="appearance" />);
  await ready();
  await act(async () => {
    await settings.updateTheme("dark");
    await settings.updateLanguage("zh");
    await settings.updateCodeBlockShowLineNumbers(true);
  });
  expect(settings.language).toBe("zh");
  expect(mocks.theme).toHaveBeenCalledWith("dark");
  expect(writes("/api/settings/ui")).toHaveLength(3);
  expect(writes("/api/settings/ui").map(([, init]) => JSON.parse(String(init.body)))).toEqual([
    { theme: "dark" },
    { language: "zh" },
    { code_block_show_line_numbers: true },
  ]);
  expect(settings.hasUnsavedChanges).toBe(false);
  expect(stored).toBeNull();
});

it("keeps UI preference writes out of saved drafts", async () => {
  const view = render(<App page="appearance" />);
  await ready();
  await act(() => settings.updateCodeBlockShowLineNumbers(true));
  expect(JSON.parse(String(writes("/api/settings/ui")[0][1].body))).toEqual({ code_block_show_line_numbers: true });
  await act(() => settings.saveDraft());
  expect(stored?.extensions?.ui).toBeUndefined();
  expect(settings.hasUnsavedChanges).toBe(false);
  view.unmount();
});

it("persists the current browser theme as the account theme immediately", async () => {
  resources.ui.theme = "glass";
  render(<App page="appearance" />);
  await ready();
  await act(() => settings.updateTheme("snow"));
  expect(settings.hasUnsavedChanges).toBe(false);
  expect(JSON.parse(String(writes("/api/settings/ui")[0][1].body))).toEqual({ theme: "snow" });
  expect(resources.ui.theme).toBe("snow");
});

it("removes pending state when an edit is reverted", async () => {
  render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/draft" },
  });
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/original" },
  });
  expect(settings.draftState).toBe("clean");
});

it("stages default and task model choices against newly added draft models", async () => {
  render(<App page="" />);
  await ready();
  await act(async () =>
    settings.mutateCatalog((next) => {
      next.services.llm.profiles.push({
        id: "p",
        name: "new",
        binding: "custom",
        base_url: "",
        api_key: "",
        api_version: "",
        models: [{ id: "m", name: "m", model: "m" }],
      });
      stageRegistryAction(next, {
        kind: "default",
        service: "llm",
        profile_id: "p",
        model_id: "m",
      });
      stageRegistryAction(next, {
        kind: "task_choice",
        task: {
          mode: "reference",
          selection: { profile_id: "p", model_id: "m" },
        },
      });
    }),
  );
  expect(settings.draft.services.task.mode).toBe("reference");
  expect(live.services.llm.profiles).toHaveLength(0);
  await act(() => settings.applyCatalog());
  expect(live.services.llm.active_model_id).toBe("m");
  expect(live.services.task.selection?.model_id).toBe("m");
});

it("applies a restored draft while its editor is mounted without reverting the display", async () => {
  stored = {
    catalog: live,
    extensions: { workspace: { path: "/restored" } },
  };
  render(<App />);
  await ready();
  await waitFor(() =>
    expect(screen.getByLabelText("workspace")).toHaveValue("/restored"),
  );
  await act(() => settings.applyCatalog());
  expect(settings.draftState).toBe("clean");
  expect(screen.getByLabelText("workspace")).toHaveValue("/restored");
});

it("keeps the toolbar available when reverting an already saved draft", async () => {
  render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/draft" },
  });
  await act(() => settings.saveDraft());
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/original" },
  });
  expect(settings.draftState).toBe("unsaved");
  await act(() => settings.discardDraft());
  expect(stored).toBeNull();
  expect(settings.draftState).toBe("clean");
});

it("stages parser URL edits immediately and keeps them when changing parser panels", async () => {
  resources["document-parsing"] = {
    engine: "docling",
    engines: {
      docling: { mode: "remote", api_base_url: "http://parser-old" },
      tika: { server_url: "http://tika-old" },
      mineru: { mode: "local" },
    },
    available_engines: [
      { id: "docling", name: "Docling", available: true },
      { id: "tika", name: "Tika", available: true },
    ],
    readiness: {},
    installable: [],
    mineru: { api_token_set: false },
  };
  const view = render(<App page="document-parsing" />);
  await ready();
  fireEvent.change(await screen.findByDisplayValue("http://parser-old"), {
    target: { value: "http://parser-draft" },
  });
  expect(settings.draftState).toBe("unsaved");
  expect(writes("/api/settings/document-parsing")).toHaveLength(0);
  expect(
    screen.queryByRole("button", { name: "Save remote server" }),
  ).toBeNull();
  view.rerender(<App page="" />);
  await act(() => settings.applyCatalog());
  expect(resources["document-parsing"].engines.docling.api_base_url).toBe(
    "http://parser-draft",
  );
  expect(resources["document-parsing"].engines).not.toHaveProperty("mineru");
});

it("shows a retired saved parser and stages an explicit switch to Text-only", async () => {
  resources["document-parsing"] = {
    engine: "pymupdf4llm",
    engines: { pymupdf4llm: { write_images: false }, text_only: {} },
    available_engines: [
      { id: "pymupdf4llm", name: "PyMuPDF4LLM", available: false },
      { id: "text_only", name: "Text-only", available: true },
    ],
    readiness: {},
    installable: [],
    mineru: { api_token_set: false },
  };
  const view = render(<App page="document-parsing" />);
  await ready();
  expect(await screen.findByText(/Your saved PyMuPDF4LLM engine is unavailable/)).toBeVisible();
  expect(screen.queryByRole("button", { name: /PyMuPDF4LLM/ })).toBeNull();
  expect(writes("/api/settings/document-parsing")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: /Text-only/ }));
  view.rerender(<App page="" />);
  await act(() => settings.applyCatalog());
  expect(resources["document-parsing"].engine).toBe("text_only");
  expect(resources["document-parsing"].engines).not.toHaveProperty("pymupdf4llm");
});

it("stages MinerU credentials and restores them when revisiting the page", async () => {
  resources.mineru = {
    settings: { mode: "cloud", api_base_url: "http://mineru" },
    api_token_set: false,
  };
  const view = render(<App page="mineru" />);
  await ready();
  fireEvent.change(await screen.findByPlaceholderText("Paste API token"), {
    target: { value: "test-only-token" },
  });
  expect(settings.draftState).toBe("unsaved");
  expect(writes("/api/settings/mineru")).toHaveLength(0);
  view.rerender(<App page="" />);
  view.rerender(<App page="mineru" />);
  expect(await screen.findByPlaceholderText("Paste API token")).toHaveValue(
    "test-only-token",
  );
  await act(() => settings.discardDraft());
  expect(screen.getByPlaceholderText("Paste API token")).toHaveValue("");
});

it("applies MinerU credentials and clears dirty state cleanly", async () => {
  resources.mineru = {
    settings: { mode: "cloud", api_base_url: "http://mineru" },
    api_token_set: false,
  };
  render(<App page="mineru" />);
  await ready();
  fireEvent.change(await screen.findByPlaceholderText("Paste API token"), {
    target: { value: "applied-token" },
  });
  expect(settings.draftState).toBe("unsaved");
  await act(() => settings.applyCatalog());
  expect(writes("/api/settings/mineru")).toHaveLength(1);
  expect(resources.mineru.api_token).toBe("applied-token");
  expect(settings.draftState).toBe("clean");
  expect(settings.hasUnsavedChanges).toBe(false);
});

it("applies MinerU credentials from within document-parsing page without leaving unsaved state", async () => {
  resources["document-parsing"] = {
    engine: "mineru",
    engines: {
      mineru: { mode: "local", api_base_url: "https://mineru.net" },
    },
    available_engines: [
      { id: "mineru", name: "MinerU", available: true },
    ],
    readiness: { mineru: { ready: true } },
    installable: [],
    mineru: { api_token_set: false },
  };
  resources.mineru = {
    settings: { mode: "local", api_base_url: "https://mineru.net" },
    api_token_set: false,
  };
  render(<App page="document-parsing" />);
  await ready();
  fireEvent.click(await screen.findByRole("button", { name: "Cloud API" }));
  fireEvent.change(await screen.findByPlaceholderText("Paste API token"), {
    target: { value: "cloud-token-123" },
  });
  expect(settings.draftState).toBe("unsaved");
  await act(() => settings.applyCatalog());
  expect(writes("/api/settings/mineru")).toHaveLength(1);
  expect(settings.draftState).toBe("clean");
  expect(settings.hasUnsavedChanges).toBe(false);
});

it("allows incomplete model drafts but blocks Apply before writing any live settings", async () => {
  render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), {
    target: { value: "/draft" },
  });
  await act(async () =>
    settings.mutateCatalog((next) => {
      next.services.llm.profiles.push({
        id: "new",
        name: "new",
        binding: "custom",
        api_key: "",
        api_version: "",
        base_url: "",
        models: [{ id: "new", name: "new", model: "" }],
      });
    }),
  );
  await act(() => settings.saveDraft());
  expect(stored.catalog.services.llm.profiles[0].models[0].model).toBe("");
  await act(() => settings.applyCatalog());
  expect(settings.draftState).toBe("saved");
  expect(writes("/api/settings/workspace")).toHaveLength(0);
  expect(live.services.llm.profiles).toHaveLength(0);
});

it("preserves the distinction between untouched and explicitly cleared MinerU tokens", async () => {
  resources.mineru = {
    settings: { mode: "cloud", api_base_url: "http://mineru" },
    api_token_set: true,
  };
  render(<App page="mineru" />);
  await ready();
  const token = await screen.findByPlaceholderText("••••••••••••");
  fireEvent.click(screen.getByRole("button", { name: "Show API token" }));
  expect(token).toHaveAttribute("type", "text");
  expect(settings.hasUnsavedChanges).toBe(false);
  fireEvent.change(token, { target: { value: "replacement" } });
  fireEvent.change(token, { target: { value: "" } });
  expect(settings.hasUnsavedChanges).toBe(true);
  await act(() => settings.applyCatalog());
  expect(JSON.parse(String(writes("/api/settings/mineru")[0][1].body))).toHaveProperty("api_token", "");
});

it("keeps edits made while Apply is pending for the next Apply", async () => {
  render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), { target: { value: "/first" } });
  const implementation = mocks.fetch.getMockImplementation()!;
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  mocks.fetch.mockImplementation(async (url, init) => {
    if (url === "/api/settings/workspace" && init?.method === "PUT") await gate;
    return implementation(url, init);
  });
  let applying!: Promise<void>;
  act(() => { applying = settings.applyCatalog(); });
  await waitFor(() => expect(writes("/api/settings/workspace")).toHaveLength(1));
  fireEvent.change(screen.getByLabelText("workspace"), { target: { value: "/second" } });
  await act(async () => { release(); await applying; });
  expect(resources.workspace.path).toBe("/first");
  expect(screen.getByLabelText("workspace")).toHaveValue("/second");
  expect(settings.draftState).toBe("unsaved");
  await act(() => settings.applyCatalog());
  expect(resources.workspace.path).toBe("/second");
  expect(settings.draftState).toBe("clean");
});

it.each([true, false])("retains a legacy guardian draft when available settings are applied (catalog editable: %s)", async (admin) => {
  const legacy = {
    "subagent:opencode": { enabled: true, model: "restored-model", effort: "high" },
    "video-learning": { provider: "invidious" },
    "guardian:materials:former-learner": ["old-book"],
    "guardian:restrictions:former-learner": { reading: true, chat: false },
  };
  stored = { version: 1, updated_at: "2025-04-10", catalog: null, extensions: legacy };
  const original = mocks.fetch.getMockImplementation()!;
  mocks.fetch.mockImplementation(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/multi-user/") || url === "/api/subagents/settings" || url === "/api/settings/video-learning") return reply({ detail: "Unavailable" }, false);
    if (url === "/api/settings" && !admin) return reply({ ui: resources.ui });
    if (url === "/api/settings/apply") {
      live = stored.catalog;
      stored = { version: 1, updated_at: "now", catalog: null, extensions: legacy };
      return reply({ catalog: live, draft: stored });
    }
    return original(url, init);
  });
  const first = render(<App />);
  await ready();
  fireEvent.change(screen.getByLabelText("workspace"), { target: { value: "/still-supported" } });
  await act(() => settings.applyCatalog());
  expect(resources.workspace.path).toBe("/still-supported");
  expect(mocks.fetch.mock.calls.some(([url]) => String(url).startsWith("/api/multi-user/"))).toBe(false);
  expect(writes("/api/subagents/settings")).toHaveLength(0);
  expect(writes("/api/settings/video-learning")).toHaveLength(0);
  expect(stored.extensions).toEqual(legacy);
  expect(stored.catalog).toBeNull();
  expect(settings.draftState).toBe("saved");
  first.unmount();
  render(<App page="" />);
  await ready();
  expect(settings.draftState).toBe("saved");
  expect(screen.queryByRole("button", { name: "Apply changes" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Discard/i }));
  fireEvent.click(screen.getByRole("button", { name: "Discard this draft" }));
  await waitFor(() => expect(stored).toBeNull());
  expect(resources.workspace.path).toBe("/still-supported");
});

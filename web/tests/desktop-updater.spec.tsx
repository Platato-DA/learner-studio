// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ComponentProps, ReactNode } from "react";

import AboutSettingsPage from "@/features/settings/sections/AboutSettingsSection";
import DesktopAboutSettingsPage from "@/features/settings/sections/DesktopAboutSettingsSection";
import { VersionBadge } from "@/components/sidebar/VersionBadge";
import type { AppUpdateStatus, AppUpdateStatusSignal } from "@/lib/app-update";
import { useDesktopUpdaterSnapshot, type DesktopUpdaterSnapshot } from "@/lib/desktop-updater";

const apiMock = vi.hoisted(() => ({
  fetchStatus: vi.fn(),
  checkUpdate: vi.fn(),
  fetchJob: vi.fn(),
  requestUpdate: vi.fn(),
  subscribeStatus: vi.fn((_listener: (signal: AppUpdateStatusSignal) => void) => () => undefined),
}));

vi.mock("@/lib/app-update", () => ({
  checkAppUpdate: apiMock.checkUpdate,
  fetchAppUpdateJob: apiMock.fetchJob,
  fetchAppUpdateStatus: apiMock.fetchStatus,
  requestAppUpdate: apiMock.requestUpdate,
  subscribeAppUpdateStatus: apiMock.subscribeStatus,
  updateJobIsActive: (status: string) => ["pending", "handoff", "running", "restarting"].includes(status),
}));

vi.mock("@/features/settings/store/SettingsStore", () => ({
  useSettings: () => ({ applying: false, draftRevision: 0 }),
}));

vi.mock("@/features/settings/store/useStagedSettings", () => ({
  useStagedSettings: (_key: string, live: unknown) => [live, vi.fn()],
}));

vi.mock("next/link", () => ({
  default: ({
    children,
    prefetch,
    ...props
  }: Omit<ComponentProps<"a">, "prefetch"> & {
    children?: ReactNode;
    prefetch?: boolean;
  }) => (
    <a data-prefetch={String(prefetch)} {...props}>
      {children}
    </a>
  ),
}));

function interpolate(key: string, values?: Record<string, unknown>): string {
  return key.replace(/\{\{\s*([^{}]+?)\s*\}\}/g, (_match, name: string) =>
    String(values?.[name.trim()] ?? ""),
  );
}

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: interpolate,
    i18n: { language: "en" },
  }),
}));

const RELEASES_URL = "https://example.com/releases";

const browserStatus: AppUpdateStatus = {
  current_version: "0.9.0",
  corresponding_source: null,
  check_available: true,
  check_enabled: true,
  checked_at: "2026-01-03T12:00:00Z",
  cached: false,
  check_error: "",
  update_available: true,
  release: {
    version: "0.9.1",
    name: "Learner Studio 0.9.1",
    published_at: "2026-01-02T00:00:00Z",
    url: RELEASES_URL,
    excerpt: "",
    migration_warning: false,
  },
  installation: {
    mode: "pypi",
    automatic_update: true,
    command: "pip install -U deeptutor",
    reason: "",
  },
  launcher_managed: true,
  is_admin: true,
  job: null,
};

function updaterSnapshot(overrides: Partial<DesktopUpdaterSnapshot> = {}): DesktopUpdaterSnapshot {
  return {
    runtime: "desktop",
    configured: true,
    unconfigured_reason: null,
    current_version: "0.9.0",
    phase: "idle",
    checked_at: null,
    update: null,
    progress: null,
    error: null,
    releases_url: RELEASES_URL,
    ...overrides,
  };
}

function updateInfo(overrides: Partial<NonNullable<DesktopUpdaterSnapshot["update"]>> = {}) {
  return {
    version: "0.9.1",
    current_version: "0.9.0",
    pub_date: "2026-01-02T00:00:00Z",
    notes: "Fixes lesson restoration.\nImproves updater reliability.",
    target: "darwin-aarch64",
    ...overrides,
  };
}

type Invoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;
type Listener = (event: { payload: DesktopUpdaterSnapshot }) => void;

let currentSnapshot: DesktopUpdaterSnapshot;
let invoke: ReturnType<typeof vi.fn<Invoke>>;
let listener: Listener | undefined;
let unlisten: ReturnType<typeof vi.fn<() => void>>;

function installTauriBridge(
  initial: DesktopUpdaterSnapshot,
  implementations: Partial<Record<"check" | "install" | "open", (args?: Record<string, unknown>) => unknown>> = {},
) {
  currentSnapshot = initial;
  listener = undefined;
  unlisten = vi.fn<() => void>();
  invoke = vi.fn<Invoke>(async (command, args) => {
    if (command === "desktop_updater_state") return currentSnapshot;
    if (command === "desktop_check_update") return implementations.check?.(args) ?? currentSnapshot;
    if (command === "desktop_install_update") return implementations.install?.(args) ?? currentSnapshot;
    if (command === "open_external_url") return implementations.open?.(args);
    throw new Error(`unexpected command ${command}`);
  });
  window.__TAURI__ = {
    core: { invoke },
    event: {
      listen: vi.fn(async (_event: string, handler: Listener) => {
        listener = handler;
        return unlisten;
      }),
    },
  };
}

function installTauriBridgeWithoutEvents(initial: DesktopUpdaterSnapshot) {
  currentSnapshot = initial;
  invoke = vi.fn<Invoke>(async (command) => {
    if (command === "desktop_updater_state") return currentSnapshot;
    throw new Error(`unexpected command ${command}`);
  });
  window.__TAURI__ = {
    core: { invoke },
  };
}

function stateInvokeCalls() {
  return invoke.mock.calls.filter(([command]) => command === "desktop_updater_state").length;
}

function emitSnapshot(next: DesktopUpdaterSnapshot) {
  currentSnapshot = next;
  act(() => {
    listener?.({ payload: next });
  });
}

async function renderDesktopAbout(initial: DesktopUpdaterSnapshot) {
  render(<DesktopAboutSettingsPage />);
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_updater_state", undefined));
  await waitFor(() => expect(listener).toBeTruthy());
  expect(currentSnapshot).toEqual(initial);
}

beforeEach(() => {
  apiMock.fetchStatus.mockReset();
  apiMock.checkUpdate.mockReset();
  apiMock.fetchJob.mockReset();
  apiMock.requestUpdate.mockReset();
  apiMock.fetchStatus.mockResolvedValue({ corresponding_source: null });
  apiMock.subscribeStatus.mockClear();
});

afterEach(() => {
  delete window.__TAURI__;
  vi.useRealTimers();
});

it("shows an unconfigured desktop build without an update action or a red error", async () => {
  const unconfigured = updaterSnapshot({
    configured: false,
    unconfigured_reason: "official_release_source_not_configured",
  });
  installTauriBridge(unconfigured);

  await renderDesktopAbout(unconfigured);

  expect((await screen.findAllByText("This build does not have an official release source configured.")).length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "Check now" })).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("surfaces an invalid updater configuration as a configuration problem", async () => {
  const invalid = updaterSnapshot({
    configured: false,
    unconfigured_reason: "invalid_updater_configuration",
    phase: "error",
    error: {
      code: "not_configured",
      message: "updater endpoints and pubkey must be configured together",
      retryable: false,
      manual_url: null,
    },
  });
  installTauriBridge(invalid);

  await renderDesktopAbout(invalid);

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("The update configuration is invalid. Reinstall Learner Studio or repair the release-source configuration before retrying.");
  expect(alert).toHaveTextContent("updater endpoints and pubkey must be configured together");
  expect(screen.queryByRole("button", { name: "Check now" })).not.toBeInTheDocument();
});

it("checks on demand and reports an up-to-date desktop build", async () => {
  const upToDate = updaterSnapshot({
    phase: "up_to_date",
    checked_at: "2026-01-03T12:00:00Z",
  });
  installTauriBridge(upToDate, { check: () => upToDate });

  await renderDesktopAbout(upToDate);

  expect(screen.getAllByText("Up to date").length).toBeGreaterThan(0);
  expect(screen.getByText(/Last checked /)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_check_update", undefined));
});

it("shows release details, confirms once, closes the dialog, and starts the in-place install", async () => {
  const available = updaterSnapshot({
    phase: "available",
    checked_at: "2026-01-03T12:00:00Z",
    update: updateInfo(),
  });
  let finishInstall!: (snapshot: DesktopUpdaterSnapshot) => void;
  const installPromise = new Promise<DesktopUpdaterSnapshot>((resolve) => {
    finishInstall = resolve;
  });
  installTauriBridge(available, { install: () => installPromise });

  await renderDesktopAbout(available);

  expect(screen.getByText(/Fixes lesson restoration/)).toBeInTheDocument();
  expect(screen.getByText(/Published /)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Update to v0.9.1" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog).toHaveTextContent("Learner Studio will download and verify the signed update, briefly stop local services, replace this app in place, and restart. Your learning data and settings are preserved.");

  fireEvent.click(within(dialog).getByRole("button", { name: "Update and restart" }));

  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_install_update", undefined));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());

  const downloading = updaterSnapshot({
    phase: "downloading",
    update: updateInfo(),
    progress: {
      downloaded_bytes: 50 * 1024 * 1024,
      total_bytes: 100 * 1024 * 1024,
      percent: 50,
    },
  });
  await act(async () => {
    finishInstall(downloading);
    await installPromise;
  });
  expect(await screen.findByText("Downloading update… 50% (50.0 MB / 100.0 MB)")).toBeInTheDocument();
});

it("keeps download progress synchronized from updater events and unlistens on unmount", async () => {
  const downloading = updaterSnapshot({
    phase: "downloading",
    update: updateInfo(),
    progress: {
      downloaded_bytes: 50 * 1024 * 1024,
      total_bytes: 100 * 1024 * 1024,
      percent: 50,
    },
  });
  installTauriBridge(downloading);

  const view = render(<DesktopAboutSettingsPage />);
  await waitFor(() => expect(listener).toBeTruthy());
  expect(await screen.findByText("Downloading update… 50% (50.0 MB / 100.0 MB)")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Check now" })).toBeDisabled();

  emitSnapshot(updaterSnapshot({
    phase: "verifying",
    update: updateInfo(),
    progress: {
      downloaded_bytes: 100 * 1024 * 1024,
      total_bytes: 100 * 1024 * 1024,
      percent: 100,
    },
  }));

  expect(await screen.findByText("Verifying update signature…")).toBeInTheDocument();
  view.unmount();
  expect(unlisten).toHaveBeenCalledTimes(1);
});

it("keeps install and restart status free of backend disconnect noise", async () => {
  apiMock.fetchStatus.mockRejectedValue(new Error("network disconnected"));
  const installing = updaterSnapshot({
    phase: "installing",
    update: updateInfo(),
  });
  installTauriBridge(installing);

  await renderDesktopAbout(installing);

  expect(await screen.findByText("Stopping local services and installing the update…")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByText(/network disconnected/)).not.toBeInTheDocument();

  emitSnapshot(updaterSnapshot({
    phase: "restarting",
    update: updateInfo(),
  }));
  expect(await screen.findByText("Update installed. Restarting Learner Studio…")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it.each([
  ["running_from_dmg", "Learner Studio is currently running from a disk image (DMG). Move it into Applications before updating."],
  ["signature_invalid", "The update package failed signature verification, so installation was blocked to protect the current version."],
] as const)("maps %s to a student-readable error with manual release fallback", async (code, message) => {
  const failed = updaterSnapshot({
    phase: "error",
    update: updateInfo(),
    error: {
      code,
      message: "low-level operating system detail",
      retryable: false,
      manual_url: RELEASES_URL,
    },
  });
  installTauriBridge(failed);

  await renderDesktopAbout(failed);

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(message);
  expect(alert).not.toHaveTextContent("low-level operating system detail");
  expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  const manualButtons = screen.getAllByRole("button", { name: "Open releases page" });
  expect(manualButtons).toHaveLength(1);
  fireEvent.click(manualButtons[0]!);
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("open_external_url", { url: RELEASES_URL }));
});

it("offers a direct install retry after a writable-directory preflight failure", async () => {
  const failed = updaterSnapshot({
    phase: "error",
    update: updateInfo(),
    error: {
      code: "install_dir_not_writable",
      message: "permission denied",
      retryable: true,
      manual_url: RELEASES_URL,
    },
  });
  installTauriBridge(failed, { install: () => updaterSnapshot({ phase: "downloading" }) });

  await renderDesktopAbout(failed);

  expect(await screen.findByText("The current application folder is not writable. Move Learner Studio to a writable Applications folder before updating.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_install_update", undefined));
});

it("retries a failed update check through the desktop bridge", async () => {
  const failed = updaterSnapshot({
    phase: "error",
    error: {
      code: "network_failed",
      message: "connection reset by peer",
      retryable: true,
      manual_url: RELEASES_URL,
    },
  });
  installTauriBridge(failed, { check: () => updaterSnapshot({ phase: "up_to_date" }) });

  await renderDesktopAbout(failed);

  expect(await screen.findByText("Unable to reach the update server or mirror. Check the network and try again.")).toBeInTheDocument();
  expect(screen.queryByText("connection reset by peer")).not.toBeInTheDocument();
  const manualButtons = screen.getAllByRole("button", { name: "Open releases page" });
  expect(manualButtons).toHaveLength(1);
  fireEvent.click(manualButtons[0]!);
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("open_external_url", { url: RELEASES_URL }));

  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_check_update", undefined));
});

it("retries a failed in-place install when the checked update is still available", async () => {
  const failed = updaterSnapshot({
    phase: "error",
    update: updateInfo(),
    error: {
      code: "install_failed",
      message: "installer exited",
      retryable: true,
      manual_url: RELEASES_URL,
    },
  });
  installTauriBridge(failed, { install: () => updaterSnapshot({ phase: "downloading" }) });

  await renderDesktopAbout(failed);

  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_install_update", undefined));
});


it("routes the About page to the desktop updater surface inside the desktop shell", async () => {
  const idle = updaterSnapshot();
  installTauriBridge(idle);

  render(<AboutSettingsPage />);

  expect(await screen.findByText("Desktop app")).toBeInTheDocument();
  expect(screen.queryByText("PyPI package")).not.toBeInTheDocument();
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("desktop_updater_state", undefined));
});

it("keeps the browser About page on the existing web update flow", async () => {
  delete window.__TAURI__;
  apiMock.fetchStatus.mockResolvedValue(browserStatus);
  apiMock.checkUpdate.mockResolvedValue(browserStatus);

  render(<AboutSettingsPage />);

  expect(await screen.findByText("PyPI package")).toBeInTheDocument();
  expect(screen.queryByText("Desktop app")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Check now" }));
  await waitFor(() => expect(apiMock.checkUpdate).toHaveBeenCalledTimes(1));
  expect(apiMock.fetchStatus).toHaveBeenCalled();
});

it("does not keep polling when the event bridge is missing and no update operation is active", async () => {
  vi.useFakeTimers();
  installTauriBridgeWithoutEvents(updaterSnapshot());

  const view = renderHook(() => useDesktopUpdaterSnapshot(true));
  await act(async () => {});
  expect(stateInvokeCalls()).toBe(1);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(2400);
  });
  expect(stateInvokeCalls()).toBe(1);
  view.unmount();
});

it("polls an active update when the event bridge is missing and stops once the update settles", async () => {
  vi.useFakeTimers();
  const downloading = updaterSnapshot({
    phase: "downloading",
    update: updateInfo(),
    progress: {
      downloaded_bytes: 50 * 1024 * 1024,
      total_bytes: 100 * 1024 * 1024,
      percent: 50,
    },
  });
  installTauriBridgeWithoutEvents(downloading);

  const view = renderHook(() => useDesktopUpdaterSnapshot(true));
  await act(async () => {});
  expect(stateInvokeCalls()).toBe(1);

  currentSnapshot = updaterSnapshot({ phase: "up_to_date" });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(800);
  });
  expect(stateInvokeCalls()).toBe(2);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(1600);
  });
  expect(stateInvokeCalls()).toBe(2);
  view.unmount();
});

it("marks an available desktop update on the compact version badge", async () => {
  installTauriBridge(updaterSnapshot({
    phase: "available",
    update: updateInfo(),
  }));

  render(<VersionBadge />);

  const link = await screen.findByRole("link", { name: /Version v0.9.0 — Update available/ });
  expect(link).toHaveAttribute("href", "/settings/about");
  expect(link.querySelector(".bg-amber-500")).not.toBeNull();
});

it("keeps the browser version badge on the existing web update status path", async () => {
  apiMock.fetchStatus.mockResolvedValue(browserStatus);
  delete window.__TAURI__;

  render(<VersionBadge />);

  await waitFor(() => expect(apiMock.subscribeStatus).toHaveBeenCalled());
  const notify = apiMock.subscribeStatus.mock.calls[0]?.[0];
  expect(notify).toBeTruthy();
  act(() => {
    notify?.({ status: browserStatus, error: "" });
  });

  const link = await screen.findByRole("link", { name: /Version v0.9.0 — Update available/ });
  expect(link.querySelector(".bg-amber-500")).toBeNull();
  expect(apiMock.fetchStatus).toHaveBeenCalledTimes(1);
});

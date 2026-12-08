// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { useEffect, useState, useSyncExternalStore } from "react";

export type DesktopUpdaterPhase =
  | "idle"
  | "checking"
  | "up_to_date"
  | "available"
  | "downloading"
  | "verifying"
  | "installing"
  | "restarting"
  | "error";

export interface DesktopUpdaterUpdateInfo {
  version: string;
  current_version: string;
  pub_date: string | null;
  notes: string | null;
  target: string;
}

export interface DesktopUpdaterProgress {
  downloaded_bytes: number;
  total_bytes: number | null;
  percent: number | null;
}

export interface DesktopUpdaterErrorInfo {
  code: string;
  message: string;
  retryable: boolean;
  manual_url: string | null;
}

export interface DesktopUpdaterSnapshot {
  runtime: string;
  configured: boolean;
  unconfigured_reason: string | null;
  current_version: string;
  phase: DesktopUpdaterPhase;
  checked_at: string | null;
  update: DesktopUpdaterUpdateInfo | null;
  progress: DesktopUpdaterProgress | null;
  error: DesktopUpdaterErrorInfo | null;
  releases_url: string | null;
}

type TauriInvoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;
type TauriListen = (
  event: string,
  handler: (event: { payload: DesktopUpdaterSnapshot }) => void,
) => Promise<() => void>;

declare global {
  interface Window {
    __TAURI__?: {
      core?: { invoke?: TauriInvoke };
      event?: { listen?: TauriListen };
    };
  }
}

export const DESKTOP_UPDATER_EVENT = "learner-studio://updater-state";

export function isDesktopShell(): boolean {
  return typeof window !== "undefined" && typeof window.__TAURI__?.core?.invoke === "function";
}

const subscribeDesktopShell = () => () => {};

export function useIsDesktopShell(): boolean {
  return useSyncExternalStore(subscribeDesktopShell, isDesktopShell, () => false);
}

async function invokeDesktop<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const invoke = window.__TAURI__?.core?.invoke;
  if (typeof invoke !== "function") throw new Error("Desktop updater bridge is unavailable");
  return (await invoke(command, args)) as T;
}

export function fetchDesktopUpdaterState(): Promise<DesktopUpdaterSnapshot> {
  return invokeDesktop<DesktopUpdaterSnapshot>("desktop_updater_state");
}

export function checkDesktopUpdate(): Promise<DesktopUpdaterSnapshot> {
  return invokeDesktop<DesktopUpdaterSnapshot>("desktop_check_update");
}

export function installDesktopUpdate(): Promise<DesktopUpdaterSnapshot> {
  return invokeDesktop<DesktopUpdaterSnapshot>("desktop_install_update");
}

export function openDesktopExternalUrl(url: string): Promise<void> {
  return invokeDesktop<void>("open_external_url", { url });
}

export function listenDesktopUpdaterState(
  listener: (snapshot: DesktopUpdaterSnapshot) => void,
): Promise<() => void> {
  const listen = window.__TAURI__?.event?.listen;
  if (typeof listen !== "function") return Promise.reject(new Error("Tauri event bridge is unavailable"));
  return listen(DESKTOP_UPDATER_EVENT, (event) => listener(event.payload));
}

export function desktopOperationInProgress(snapshot: DesktopUpdaterSnapshot | null): boolean {
  return ["checking", "downloading", "verifying", "installing", "restarting"].includes(snapshot?.phase ?? "");
}

export function desktopErrorKey(code: string | undefined): string {
  switch (code) {
    case "running_from_dmg":
      return "Learner Studio is currently running from a disk image (DMG). Move it into Applications before updating.";
    case "install_dir_not_writable":
      return "The current application folder is not writable. Move Learner Studio to a writable Applications folder before updating.";
    case "signature_invalid":
      return "The update package failed signature verification, so installation was blocked to protect the current version.";
    case "network_failed":
      return "Unable to reach the update server or mirror. Check the network and try again.";
    case "not_configured":
      return "The update configuration is invalid. Reinstall Learner Studio or repair the release-source configuration before retrying.";
    case "invalid_download_url":
      return "The update server returned an unsafe download address, so the update was blocked.";
    default:
      return "The in-place update did not complete. You can retry or download the release manually.";
  }
}

export function formatMegabytes(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function useDesktopUpdaterSnapshot(
  enabled: boolean,
  operationActive = false,
): {
  snapshot: DesktopUpdaterSnapshot | null;
  loadError: string;
  setSnapshot: (snapshot: DesktopUpdaterSnapshot) => void;
} {
  const [snapshot, setSnapshotState] = useState<DesktopUpdaterSnapshot | null>(null);
  const [loadError, setLoadError] = useState("");
  const [eventsUnavailable, setEventsUnavailable] = useState(false);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let unlisten: (() => void) | undefined;
    const load = async () => {
      try {
        const next = await fetchDesktopUpdaterState();
        if (active) {
          setSnapshotState(next);
          setLoadError("");
        }
      } catch (cause) {
        if (active) setLoadError(cause instanceof Error ? cause.message : "Unable to load desktop updater state");
      }
    };
    void load();
    listenDesktopUpdaterState((next) => {
      if (active) setSnapshotState(next);
    }).then((dispose) => {
      if (active) unlisten = dispose;
      else dispose();
    }).catch(() => {
      if (active) setEventsUnavailable(true);
    });
    return () => {
      active = false;
      unlisten?.();
    };
  }, [enabled]);

  const pollingNeeded =
    enabled &&
    eventsUnavailable &&
    (operationActive || desktopOperationInProgress(snapshot));

  useEffect(() => {
    if (!pollingNeeded) return;
    let active = true;
    const load = async () => {
      try {
        const next = await fetchDesktopUpdaterState();
        if (active) {
          setSnapshotState(next);
          setLoadError("");
        }
      } catch (cause) {
        if (active) setLoadError(cause instanceof Error ? cause.message : "Unable to load desktop updater state");
      }
    };
    const poll = setInterval(() => void load(), 800);
    return () => {
      active = false;
      clearInterval(poll);
    };
  }, [pollingNeeded]);

  return {
    snapshot,
    loadError,
    setSnapshot: (next) => setSnapshotState(next),
  };
}

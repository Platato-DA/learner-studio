// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Link from "next/link";
import { useEffect, useState, type MouseEventHandler } from "react";
import { useTranslation } from "react-i18next";
import Tooltip from "@/shared/ui/Tooltip";

import {
  fetchAppUpdateStatus,
  subscribeAppUpdateStatus,
  type AppUpdateStatus,
} from "@/lib/app-update";
import { useDesktopUpdaterSnapshot, useIsDesktopShell } from "@/lib/desktop-updater";

interface VersionBadgeProps {
  onNavigate?: MouseEventHandler<HTMLAnchorElement>;
  statusOnly?: boolean;
}

const FALLBACK_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "";

function displayVersion(version: string): string {
  const trimmed = version.trim();
  if (!trimmed) return "";
  return trimmed.startsWith("v") ? trimmed : `v${trimmed}`;
}

export function VersionBadge({ onNavigate, statusOnly = false }: VersionBadgeProps) {
  const { t } = useTranslation();
  const desktop = useIsDesktopShell();
  const [status, setStatus] = useState<AppUpdateStatus | null>(null);
  const [error, setError] = useState("");
  const { snapshot: desktopSnapshot } = useDesktopUpdaterSnapshot(desktop);

  useEffect(() => {
    if (desktop) return;
    let active = true;
    const controller = new AbortController();
    const unsubscribe = subscribeAppUpdateStatus((signal) => {
      if (!active) return;
      if (signal.status) setStatus(signal.status);
      setError(signal.error);
    });

    void fetchAppUpdateStatus(controller.signal).catch((cause) => {
      if (!active || controller.signal.aborted) return;
      setError(
        cause instanceof Error ? cause.message : "Unable to check for updates",
      );
    });

    return () => {
      active = false;
      controller.abort();
      unsubscribe();
    };
  }, [desktop]);

  const state = desktop
    ? desktopSnapshot?.phase === "available"
      ? {
          tone: "text-amber-700 dark:text-amber-300",
          label: t("Update available"),
          dot: true,
        }
      : desktopSnapshot?.phase === "error"
        ? {
            tone: "text-red-600 dark:text-red-400",
            label: t("Status check failed"),
            dot: false,
          }
        : {
            tone: "text-[var(--muted-foreground)]",
            label: desktopSnapshot
              ? desktopSnapshot.phase === "up_to_date"
                ? t("Up to date")
                : t("Version {{version}}", {
                    version: displayVersion(desktopSnapshot.current_version),
                  })
              : t("Checking..."),
            dot: false,
          }
    : error
      ? { tone: "text-red-600 dark:text-red-400", label: t("Status check failed"), dot: false }
      : status?.update_available
        ? { tone: "text-amber-700 dark:text-amber-300", label: t("Update available"), dot: false }
        : status?.release
          ? { tone: "text-[var(--muted-foreground)]", label: t("Up to date"), dot: false }
          : status && !status.check_enabled
            ? { tone: "text-[var(--muted-foreground)]", label: t("Version checks are disabled."), dot: false }
            : {
                tone: "text-[var(--muted-foreground)]",
                label: status ? t("Not checked yet") : t("Checking..."),
                dot: false,
              };
  const version = displayVersion(
    desktop
      ? desktopSnapshot?.current_version || FALLBACK_VERSION
      : status?.current_version || FALLBACK_VERSION,
  );
  const versionText = t("Version {{version}}", { version });
  const accessibleName = `${versionText} — ${state.label}`;
  const badgeStyle = `flex h-8 w-full min-w-0 shrink-0 items-center justify-center rounded-lg px-1 text-[9.5px] font-medium leading-none tabular-nums tracking-tight ${state.tone}`;
  const content = (
    <>
      <span className="min-w-0 truncate">{version}</span>
      {state.dot && <span aria-hidden className="ml-0.5 h-1 w-1 shrink-0 rounded-full bg-amber-500" />}
    </>
  );
  if (statusOnly) {
    return <div role="status" aria-label={accessibleName} className={badgeStyle}>{content}</div>;
  }

  return (
    <Tooltip label={accessibleName} side="right">
      <Link
        href="/settings/about"
        prefetch={false}
        onClick={onNavigate}
        aria-label={accessibleName}
        className={`${badgeStyle} transition-colors hover:bg-background/50 hover:text-[var(--foreground)]`}
      >
        {content}
      </Link>
    </Tooltip>
  );
}

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowUpRight,
  Check,
  CircleAlert,
  Download,
  RefreshCw,
  RotateCw,
} from "lucide-react";
import Link from "next/link";
import { useTranslation } from "react-i18next";

import { Brand } from "@/components/common/LearnerBrand";
import {
  SettingRow,
  SettingSection,
  SettingsPageHeader,
} from "@/components/settings/shared";
import Button from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { apiUrl } from "@/lib/api";
import { fetchAppUpdateStatus, type AppUpdateStatus } from "@/lib/app-update";
import {
  checkDesktopUpdate,
  desktopErrorKey,
  desktopOperationInProgress,
  formatMegabytes,
  installDesktopUpdate,
  openDesktopExternalUrl,
  useDesktopUpdaterSnapshot,
  type DesktopUpdaterSnapshot,
} from "@/lib/desktop-updater";
import { normalizeVersionTag } from "@/lib/version";
import { scopedUrl } from "@/lib/workspace-scope";

function updaterDate(value: string | null | undefined, language: string, time: boolean): string {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleString(language.toLowerCase().startsWith("zh") ? "zh-CN" : "en-US", {
    dateStyle: "medium",
    ...(time ? { timeStyle: "short" as const } : {}),
  });
}

function checkedTime(snapshot: DesktopUpdaterSnapshot | null, language: string): string {
  return updaterDate(snapshot?.checked_at, language, true);
}

export default function DesktopAboutSettingsPage() {
  const { t, i18n } = useTranslation();
  const [actionBusy, setActionBusy] = useState(false);
  const { snapshot, loadError, setSnapshot } = useDesktopUpdaterSnapshot(true, actionBusy);
  const [webStatus, setWebStatus] = useState<AppUpdateStatus | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    let active = true;
    fetchAppUpdateStatus()
      .then((status) => {
        if (active) setWebStatus(status);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  const busy = desktopOperationInProgress(snapshot) || actionBusy;
  const currentVersion =
    normalizeVersionTag(snapshot?.current_version) ??
    normalizeVersionTag(process.env.NEXT_PUBLIC_APP_VERSION) ??
    "—";
  const isChinese = i18n.language?.toLowerCase().startsWith("zh");
  const checkedAt = useMemo(
    () => checkedTime(snapshot, i18n.language ?? "en"),
    [i18n.language, snapshot],
  );
  const update = snapshot?.update ?? null;
  const publishedAt = updaterDate(update?.pub_date, i18n.language ?? "en", false);
  const progress = snapshot?.progress ?? null;
  const phase = snapshot?.phase ?? "idle";
  const manualUrl = snapshot?.error?.manual_url ?? snapshot?.releases_url ?? null;

  const check = useCallback(async () => {
    setActionBusy(true);
    setActionError("");
    try {
      setSnapshot(await checkDesktopUpdate());
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : (t("Unable to check for updates.") as string));
    } finally {
      setActionBusy(false);
    }
  }, [setSnapshot, t]);

  const install = useCallback(async () => {
    setConfirmOpen(false);
    setActionBusy(true);
    setActionError("");
    try {
      setSnapshot(await installDesktopUpdate());
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : (t("Unable to start the update.") as string));
    } finally {
      setActionBusy(false);
    }
  }, [setSnapshot, t]);

  const retry = useCallback(() => {
    if (snapshot?.update && snapshot.error?.code !== "network_failed") void install();
    else void check();
  }, [check, install, snapshot]);

  const openReleases = useCallback(() => {
    if (!manualUrl) return;
    void openDesktopExternalUrl(manualUrl).catch(() => {
      window.open(manualUrl, "_blank", "noopener,noreferrer");
    });
  }, [manualUrl]);

  const statusLine = (() => {
    if (phase === "downloading") {
      if (progress?.total_bytes) {
        return t("Downloading update… {{percent}}% ({{downloaded}} / {{total}})", {
          percent: progress.percent ?? 0,
          downloaded: formatMegabytes(progress.downloaded_bytes),
          total: formatMegabytes(progress.total_bytes),
        });
      }
      return t("Downloading update… {{downloaded}}", {
        downloaded: formatMegabytes(progress?.downloaded_bytes ?? 0),
      });
    }
    if (phase === "verifying") return t("Verifying update signature…");
    if (phase === "installing") return t("Stopping local services and installing the update…");
    if (phase === "restarting") return t("Update installed. Restarting Learner Studio…");
    if (phase === "checking") return t("Checking for updates…");
    return "";
  })();

  return (
    <div data-tour="tour-about" className="pb-8">
      <SettingsPageHeader
        title={t("About")}
        description={t("Learner Studio version, release channel, and update options.")}
      />

      <section className="relative mb-10 overflow-hidden border-y border-[var(--border)]/60 py-7">
        <div aria-hidden className="pointer-events-none absolute -right-12 -top-16 h-40 w-40 rounded-full border-[28px] border-[var(--foreground)]/[0.025]" />
        <div className="relative flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <Brand className="mb-5 text-[var(--foreground)]" />
            <div className="mb-2 flex items-center gap-2 text-[11px] font-medium uppercase tracking-[0.16em] text-[var(--muted-foreground)]">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              {t("Running version")}
            </div>
            <div className="font-serif text-[38px] font-semibold leading-none tracking-[-0.035em] text-[var(--foreground)]">
              {currentVersion}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {manualUrl && phase !== "error" && (
              <button
                type="button"
                onClick={openReleases}
                className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12px] font-medium text-[var(--muted-foreground)] transition-colors hover:bg-[var(--accent)] hover:text-[var(--foreground)]"
              >
                {t("Open releases page")}
                <ArrowUpRight className="h-3.5 w-3.5" />
              </button>
            )}
            {snapshot?.configured && (
              <Button
                type="button"
                size="sm"
                variant="secondary"
                loading={phase === "checking" || actionBusy}
                disabled={busy}
                icon={<RefreshCw className="h-3.5 w-3.5" />}
                onClick={() => void check()}
              >
                {t("Check now")}
              </Button>
            )}
            {phase === "available" && update && (
              <Button
                type="button"
                size="sm"
                disabled={busy}
                icon={<Download className="h-3.5 w-3.5" />}
                onClick={() => setConfirmOpen(true)}
              >
                {t("Update to {{version}}", { version: normalizeVersionTag(update.version) ?? update.version })}
              </Button>
            )}
          </div>
        </div>
      </section>

      {(loadError || actionError) && !desktopOperationInProgress(snapshot) && (
        <div className="mb-7 flex items-start gap-2 border-l-2 border-red-500/70 py-1 pl-3 text-[12.5px] leading-relaxed text-red-600 dark:text-red-400">
          <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{actionError || loadError}</span>
        </div>
      )}

      <SettingSection title={isChinese ? "使用帮助" : "Help"}>
        <div className="flex flex-wrap gap-x-6 gap-y-1">
          {[
            ["/studio?examples=1", isChinese ? "试用示例课" : "Try a sample course"],
            ["/settings/connections", isChinese ? "连接或更换模型" : "Connect a model"],
            ["/settings/data-migration", isChinese ? "导出或删除学习数据" : "Export or delete study data"],
          ].map(([href, label]) => (
            <Link key={href} href={scopedUrl(href)} className="inline-flex min-h-10 items-center gap-1 text-sm underline underline-offset-4">
              {label}<ArrowUpRight size={13} aria-hidden />
            </Link>
          ))}
        </div>
      </SettingSection>

      <SettingSection title={t("Software")}>
        <SettingRow title={t("Current version")} control={<CodeValue value={currentVersion} />} />
        <SettingRow
          title={t("Installation")}
          control={<span className="text-[12.5px] text-[var(--foreground)]">{t("Desktop app")}</span>}
        />
        <SettingRow
          title={t("Release channel")}
          control={<span className="text-[12.5px] text-[var(--foreground)]">{t("Stable")}</span>}
        />
      </SettingSection>

      <SettingSection
        title={t("Updates")}
        description={
          snapshot?.configured
            ? isChinese
              ? "只有点按「立即检查」时才会访问更新服务器。"
              : "The update server is contacted only when you choose Check now."
            : isChinese
              ? "当前版本尚未设置官方发布源。"
              : "This build does not have an official release source configured."
        }
      >
        <SettingRow
          title={t("Latest stable release")}
          description={
            checkedAt
              ? t("Last checked {{time}}", { time: checkedAt })
              : snapshot?.configured
                ? t("Not checked yet")
                : t("No official release source is configured for this build.")
          }
          control={
            <div className="flex items-center gap-2">
              {phase === "up_to_date" && <Check className="h-3.5 w-3.5 text-emerald-500" />}
              <CodeValue value={normalizeVersionTag(update?.version) ?? update?.version ?? (phase === "up_to_date" ? currentVersion : "—")} />
            </div>
          }
        />

        {statusLine && (
          <div className="border-t border-[var(--border)]/50 py-4" aria-live="polite">
            <div className="mb-2 flex items-center gap-2 text-[12.5px] font-medium text-sky-700 dark:text-sky-400">
              <RotateCw className="h-3.5 w-3.5 animate-spin" />
              {statusLine}
            </div>
            {(phase === "downloading" || phase === "verifying") && (
              <div className="h-1.5 overflow-hidden rounded-full bg-[var(--accent)]">
                <div
                  className={`h-full rounded-full bg-sky-500 transition-[width] ${progress?.percent == null ? "w-1/3 animate-pulse" : ""}`}
                  style={progress?.percent == null ? undefined : { width: `${progress.percent}%` }}
                />
              </div>
            )}
          </div>
        )}

        {phase === "up_to_date" && (
          <div className="flex items-center gap-2 border-t border-[var(--border)]/50 py-3.5 text-[12.5px] text-emerald-700 dark:text-emerald-400">
            <Check className="h-4 w-4" />
            {t("Up to date")}
          </div>
        )}

        {phase === "available" && update && (update.notes || publishedAt) && (
          <div className="border-t border-[var(--border)]/50 py-4">
            <div className="mb-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              {update.notes && (
                <span className="text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--muted-foreground)]">
                  {t("What changed")}
                </span>
              )}
              {publishedAt && (
                <span className="text-[11.5px] text-[var(--muted-foreground)]">
                  {t("Published {{date}}", { date: publishedAt })}
                </span>
              )}
            </div>
            {update.notes && (
              <p className="max-w-2xl whitespace-pre-line text-[12.5px] leading-6 text-[var(--muted-foreground)]">
                {update.notes}
              </p>
            )}
          </div>
        )}

        {phase === "error" && snapshot?.error && (
          <div className="border-t border-[var(--border)]/50 py-4" role="alert">
            <div className="flex items-start gap-2 text-[12.5px] leading-relaxed text-red-600 dark:text-red-400">
              <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <p>{t(desktopErrorKey(snapshot.error.code))}</p>
                {snapshot.error.code === "not_configured" && snapshot.error.message && (
                  <p className="mt-1 text-[11.5px] text-[var(--muted-foreground)]">{snapshot.error.message}</p>
                )}
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {snapshot.error.retryable && (
                <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={retry}>
                  {t("Retry")}
                </Button>
              )}
              {manualUrl && (
                <Button type="button" size="sm" variant="secondary" onClick={openReleases} icon={<ArrowUpRight className="h-3.5 w-3.5" />}>
                  {t("Open releases page")}
                </Button>
              )}
            </div>
          </div>
        )}
      </SettingSection>

      <SettingSection title={t("Project")}>
        <p className="mb-3 text-[12.5px] leading-relaxed text-[var(--muted-foreground)]">
          {isChinese
            ? "learner studio 以 AGPL-3.0-only 许可发布；对应源码与上游许可文本随本版本源码归档一并提供。"
            : "learner studio is licensed AGPL-3.0-only; corresponding source and upstream license texts ship with this version\u2019s source archive."}
        </p>
        {webStatus?.corresponding_source && (
          <a
            href={apiUrl("/api/system/corresponding-source")}
            download
            className="group flex items-center justify-between gap-5 border-t border-[var(--border)]/50 py-3.5"
          >
            <div>
              <div className="text-[13.5px] font-medium text-[var(--foreground)]">
                {t("Corresponding Source for this version")}
              </div>
              <p className="mt-1 text-[12px] text-[var(--muted-foreground)]">
                {t("Download the source archive for Learner Studio {{version}}", {
                  version: webStatus.corresponding_source.version,
                })}
              </p>
            </div>
            <Download className="h-4 w-4 text-[var(--muted-foreground)]" />
          </a>
        )}
      </SettingSection>

      <ConfirmDialog
        open={confirmOpen}
        title={t("Update and restart Learner Studio?")}
        confirmLabel={t("Update and restart")}
        busy={actionBusy}
        busyLabel={t("Preparing update…")}
        onConfirm={() => void install()}
        onCancel={() => setConfirmOpen(false)}
      >
        {t(
          "Learner Studio will download and verify the signed update, briefly stop local services, replace this app in place, and restart. Your learning data and settings are preserved.",
        )}
      </ConfirmDialog>
    </div>
  );
}

function CodeValue({ value }: { value: string }) {
  return (
    <code className="rounded-md bg-[var(--accent)]/60 px-2 py-1 text-[11.5px] tabular-nums text-[var(--foreground)]">
      {value}
    </code>
  );
}

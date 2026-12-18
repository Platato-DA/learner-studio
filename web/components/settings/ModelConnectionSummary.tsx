// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { ExternalLink, LoaderCircle, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSettings } from "@/features/settings/store/SettingsStore";
import { ModelConnectionDialog } from "@/features/learner-studio/ModelConnectionCard";
import {
  modelConnectionCopy,
  modelSetupStatusDescription,
  modelSetupStatusLabel,
} from "@/features/learner-studio/model-connection-copy";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";
import {
  getModelSetup,
  modelSetupV1Enabled,
  testSavedStudyModel,
  type ConnectionStatus,
  type ModelSetupState,
} from "@/lib/model-connection-api";
import { SettingSection } from "./shared";

const actionClass =
  "motion-press inline-flex min-h-10 items-center justify-center gap-2 rounded-full border border-[var(--border)] px-4 py-2 text-sm font-medium hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-50";
const primaryActionClass =
  "motion-press inline-flex min-h-10 items-center justify-center gap-2 rounded-full bg-[var(--primary)] px-4 py-2 text-sm font-medium text-[var(--primary-foreground)] hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:cursor-not-allowed disabled:opacity-50";
const statusBadgeClass =
  "inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] px-2.5 py-1 text-xs font-medium";

export default function ModelConnectionSummary() {
  const { language } = useSpaceCopy();
  const zh = language === "zh";
  const copy = modelConnectionCopy(zh);
  const { reloadSettings } = useSettings();
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ModelSetupState | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testNotice, setTestNotice] = useState("");
  const alive = useRef(true);
  const testGuard = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    if (!modelSetupV1Enabled()) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setFailed(false);
    void getModelSetup(controller.signal)
      .then(next => {
        if (controller.signal.aborted || !alive.current) return;
        setState(next);
        setLoading(false);
      })
      .catch(() => {
        if (controller.signal.aborted || !alive.current) return;
        setState(null);
        setLoading(false);
        setFailed(true);
      });
    return () => controller.abort();
  }, [attempt]);

  if (!modelSetupV1Enabled()) return null;

  const status = failed || !state ? "read_failed" : state.status;
  const active = state?.active ?? null;
  const canConfigure = state?.can_configure && !state.offline_trial && status !== "permission_denied";
  const canTest = Boolean(canConfigure && active && (active.can_test ?? true));

  async function testConnection() {
    if (testGuard.current || testing || !state?.active) return;
    testGuard.current = true;
    setTesting(true);
    setTestNotice("");
    const current = state.active;
    try {
      const known = state.providers.find(option => option.binding === current.provider);
      const provider = known ?? {
        binding: current.provider,
        label: current.provider_label || current.provider,
        base_url: "",
        api_format: "openai_chat" as const,
        local: Boolean(current.is_local),
      };
      const result = await testSavedStudyModel({
        provider,
        model: current.model,
        baseUrl: state.connections.find(item => current.connection_id
          ? item.connection_id === current.connection_id
          : item.profile_id === current.profile_id)?.base_url,
        connectionId: current.connection_id,
        profileId: current.connection_id ? undefined : current.profile_id,
        recordStatus: true,
      });
      if (!alive.current) return;
      const fresh = await getModelSetup();
      if (!alive.current) return;
      setState(fresh);
      setFailed(false);
      setTestNotice(
        result.status === "connected" && fresh.active?.profile_id === current.profile_id &&
        fresh.active.model_id === current.model_id && fresh.active.verification === "verified"
          ? zh
            ? "连接测试通过。"
            : "Connection test passed."
          : zh
            ? `连接测试未通过：${copy.statuses[result.status as ConnectionStatus] ?? copy.statuses.failed}`
            : `Connection test failed: ${copy.statuses[result.status as ConnectionStatus] ?? copy.statuses.failed}`
      );
    } catch {
      if (!alive.current) return;
      setTestNotice(
        zh
          ? "暂时无法完成测试或读取状态，请稍后重试。已保存的设置仍在。"
          : "Could not complete the test or read the status. Your saved settings are still here; try again."
      );
    } finally {
      testGuard.current = false;
      if (alive.current) setTesting(false);
    }
  }

  const providerAndModel = active
    ? `${active.provider_label || active.provider} · ${active.model_name || active.model}`
    : ""

  return (
    <SettingSection
      title={zh ? "学习助手模型" : "Learning assistant model"}
    >
      <div
        className="rounded-xl border border-[var(--border)] p-4"
        data-model-connection-summary=""
        data-model-summary-status={status}
      >
        {loading ? (
          <p role="status" className="text-sm text-[var(--muted-foreground)]">
            {copy.loading}
          </p>
        ) : failed || !state ? (
          <div className="space-y-3">
            <p className="text-sm font-medium" data-model-summary-status-label="read_failed">
              {modelSetupStatusLabel("read_failed", zh)}
            </p>
            <p role="alert" className="text-sm leading-6 text-[var(--muted-foreground)]">
              {modelSetupStatusDescription("read_failed", zh)}
            </p>
            <button
              type="button"
              className={actionClass}
              onClick={() => setAttempt(value => value + 1)}
            >
              <RotateCcw size={15} aria-hidden />
              {copy.retry}
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <div className="text-[13px] text-[var(--muted-foreground)]">
                  {zh ? "当前模型" : "Current model"}
                </div>
                <div className="break-words text-[15px] font-medium">
                  {active
                    ? providerAndModel
                    : zh
                      ? "尚未连接模型"
                      : "No model connected"}
                </div>
              </div>
              <span className={statusBadgeClass} data-model-summary-status-label={status}>
                {modelSetupStatusLabel(status, zh)}
              </span>
            </div>
            <p className="text-sm leading-6 text-[var(--muted-foreground)]">
              {state.offline_trial
                ? zh
                  ? "离线试用不接收密钥。可以继续阅读和练习。"
                  : "Offline trials do not accept API keys. You can keep reading and practising."
                : !canConfigure && status === "not_configured"
                  ? zh
                    ? "管理员还没有配置可用模型，请联系管理员。"
                    : "An administrator has not configured a model yet; contact your administrator."
                  : modelSetupStatusDescription(status, zh)}
            </p>
            {testNotice ? (
              <p role="status" className="text-sm">
                {testNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              {canConfigure ? (
                <button
                  type="button"
                  className={primaryActionClass}
                  onClick={() => setDialogOpen(true)}
                >
                  {active
                    ? zh
                      ? "更换连接"
                      : "Change connection"
                    : zh
                      ? "连接学习助手"
                      : "Connect learning assistant"}
                </button>
              ) : null}
              {canTest && active ? (
                <button
                  type="button"
                  className={actionClass}
                  disabled={testing}
                  aria-busy={testing || undefined}
                  onClick={() => void testConnection()}
                >
                  {testing ? (
                    <LoaderCircle size={15} className="animate-spin" aria-hidden />
                  ) : (
                    <ExternalLink size={15} aria-hidden />
                  )}
                  {testing
                    ? zh
                      ? "正在测试…"
                      : "Testing…"
                    : active.verification === "verified"
                      ? zh
                        ? "重新测试"
                        : "Test again"
                      : zh
                        ? "测试连接"
                        : "Test connection"}
                </button>
              ) : null}
              {!canConfigure ? null : (
                <span className="text-xs text-[var(--muted-foreground)]">
                  {zh
                    ? "测试只在点击时运行，只发送一条短消息，不含问题或讲义。"
                    : "Testing runs only on click and sends one short message, never your question or handouts."}
                </span>
              )}
            </div>
          </div>
        )}
      </div>
      {canConfigure ? (
        <ModelConnectionDialog
          open={dialogOpen}
          initialBinding={active?.provider}
          onClose={() => setDialogOpen(false)}
          onConnected={async (_result, fresh) => {
            setDialogOpen(false);
            setFailed(false);
            setState(fresh);
            setTestNotice("");
            try {
              await reloadSettings?.();
            } catch {
              // The summary already reflects the saved state.
            }
          }}
        />
      ) : null}
    </SettingSection>
  );
}

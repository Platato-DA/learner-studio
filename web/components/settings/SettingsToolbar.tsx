// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Tooltip from "@/shared/ui/Tooltip";
import { PageContainer } from "@/components/layout/FeaturePage";
import { Loader2, Save, Undo2, Check } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useSettings } from "@/features/settings/store/SettingsStore";

/** A single, explicit save surface, visible only when there is work to do. */
export function SettingsToolbar() {
  const { t } = useTranslation();
  const {
    draftState,
    unavailableDraft,
    saving,
    applying,
    saveDraft,
    applyCatalog,
    discardDraft,
    toast,
  } = useSettings();
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const busy = saving || applying || discarding;
  if (draftState === "clean")
    return toast ? (
      <div
        role="status"
        className="pointer-events-none absolute inset-x-4 bottom-4 z-20 mx-auto w-fit max-w-[calc(100%-2rem)] break-words rounded-lg border border-[var(--border)] bg-[var(--card)] px-4 py-2 text-center text-xs text-[var(--foreground)] shadow-sm"
      >
        {toast}
      </div>
    ) : null;
  let draftHelp = t("Applies pending changes across all settings pages.");
  if (unavailableDraft === "only") {
    draftHelp = t("This version cannot apply this draft. You can keep or discard it.");
  } else if (unavailableDraft === "mixed") {
    draftHelp = t("You can apply the available settings. Other changes will stay in the draft.");
  }
  return (
    <div
      data-tour="tour-actions"
      className="shrink-0 border-t border-[var(--border)] bg-[var(--background)]"
    >
      <PageContainer spacing="toolbar" className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="min-w-0" role="status">
          <p className="text-[13px] font-medium">
            {draftState === "saved"
              ? t("Draft not applied yet")
              : t("Unsaved changes")}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--muted-foreground)]">
            {toast || draftHelp}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onClick={() => setConfirmDiscard(true)}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs text-[var(--muted-foreground)] transition-colors hover:bg-[var(--accent)] disabled:opacity-40"
          >
            <Undo2 size={14} />
            {t("Discard")}
          </button>
          {draftState === "unsaved" && <Tooltip label={t("Store these changes without putting them into effect.")} side="top">
            <button
              type="button"
              onClick={() => void saveDraft()}
              disabled={busy}
              aria-busy={saving || undefined}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 py-2 text-xs transition-colors hover:bg-[var(--accent)] disabled:opacity-40"
            >
              {saving ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Save size={14} />
              )}
              {t("Save draft")}
            </button>
          </Tooltip>}
          {unavailableDraft !== "only" && (
            <button
              type="button"
              onClick={applyCatalog}
              disabled={busy}
              aria-busy={(applying && !discarding) || undefined}
              className="motion-press inline-flex items-center gap-1.5 rounded-lg bg-[var(--foreground)] px-2.5 py-2 text-xs font-medium text-[var(--background)] disabled:opacity-40"
            >
              {applying && !discarding ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Check size={14} />
              )}
              {t("Apply changes")}
            </button>
          )}
        </div>
      </PageContainer>
      <ConfirmDialog
        open={confirmDiscard}
        title={t("Discard your changes?")}
        confirmLabel={t("Discard this draft")}
        cancelLabel={t("Keep editing")}
        busy={discarding}
        busyLabel={t("Discarding…")}
        tone="danger"
        onCancel={() => setConfirmDiscard(false)}
        onConfirm={() => {
          setDiscarding(true);
          void discardDraft().finally(() => {
            setConfirmDiscard(false);
            setDiscarding(false);
          });
        }}
      />
    </div>
  );
}

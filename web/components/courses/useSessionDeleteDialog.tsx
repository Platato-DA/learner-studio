"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { RECOVERY_PRINCIPAL_CHANGED, recoveryPrincipalEpoch } from "@/lib/recovery-principal";
import { sessionWorkspaceId, type SessionSummary } from "@/lib/session-api";
import { displaySessionTitle } from "@/lib/session-title";

export function useSessionDeleteDialog(
  sessions: readonly SessionSummary[],
  onDelete: (id: string) => void | Promise<void>,
) {
  const { t } = useTranslation();
  const [target, setTarget] = useState<{ session: SessionSummary; account: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const submitting = useRef(false);
  useEffect(() => {
    if (!target) return;
    const close = () => setTarget(null);
    window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, close);
    return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, close);
  }, [target]);

  function requestDelete(session: SessionSummary) {
    if (submitting.current) return;
    setFailed(false);
    setTarget({ session, account: recoveryPrincipalEpoch() });
  }

  async function confirm() {
    if (!target || submitting.current) return;
    const { session, account } = target;
    const current = sessions.find(row => row.session_id === session.session_id);
    if (account !== recoveryPrincipalEpoch() || !current || sessionWorkspaceId(current) !== sessionWorkspaceId(session)) {
      setTarget(null);
      return;
    }
    submitting.current = true;
    setBusy(true);
    setFailed(false);
    try {
      await onDelete(session.session_id);
      setTarget(null);
    } catch {
      setFailed(true);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const dialog = target && createPortal(
    <ConfirmDialog open title={t("Delete chat")} tone="danger" confirmLabel={t("Delete")}
      busy={busy} busyLabel={t("Deleting…")} onConfirm={() => void confirm()} onCancel={() => setTarget(null)}>
      <p className="break-words font-medium">{displaySessionTitle(target.session.title, t("New chat"))}</p>
      <p>{t("Permanently delete this chat and its tutor threads? This cannot be undone.")}</p>
      {failed && <p role="alert" className="mt-2 text-destructive">{t("Delete failed")}</p>}
    </ConfirmDialog>, document.body,
  );
  return { requestDelete, dialog };
}

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";
import { modelSetupV1Enabled } from "@/lib/model-setup-flag";
import { usePathname } from "next/navigation";
import { useTranslation } from "react-i18next";
import { useCapabilityAccess } from "./CapabilityAccessContext";

/** Compact zero-model guidance shown across learning surfaces, not in Settings/setup.
   The studio home canvas carries its own lightweight model setup entry, so the
   full-width banner stays out of its first screen. */
export default function LlmGuidanceBar() {
  const pathname = usePathname();
  if (pathname.startsWith("/settings") || pathname.startsWith("/studio/setup") || pathname === "/studio") return null;
  if (modelSetupV1Enabled()) {
    // Chat and study already own the connection action in the current task.
    if (pathname === "/studio/study" || pathname === "/chat" || pathname.startsWith("/chat/")) return null;
    if (/^\/courses\/[^/]+$/.test(pathname)) return <CourseGuidance key={pathname} path={pathname} />;
  }
  return <ModelGuidance />;
}

function CourseGuidance({ path }: { path: string }) {
  const { loading, hasLlm } = useCapabilityAccess();
  const [regularCourse, setRegularCourse] = useState(false);
  useEffect(() => {
    if (loading || hasLlm) return;
    const workspace = activeWorkspaceId();
    let active = true;
    // Only a confirmed non-example needs guidance. Keep the catalog off other routes.
    void import("@/lib/sample-spaces-api")
      .then(api => api.listSampleSpaces(workspace))
      .then(samples => {
        if (active) setRegularCourse(!samples.some(({ course_id }) =>
          course_id && path === `/courses/${encodeURIComponent(course_id)}`));
      })
      .catch(() => { if (active) setRegularCourse(false); });
    return () => { active = false; };
  }, [loading, hasLlm, path]);
  return regularCourse ? <ModelGuidance /> : null;
}

export function ModelGuidance({ onConnect, busy }: { onConnect?: () => void; busy?: boolean }) {
  const { t } = useTranslation();
  const { loading, hasLlm } = useCapabilityAccess();
  if (loading || hasLlm) return null;
  const actionClass = "shrink-0 rounded-lg bg-[var(--foreground)] px-2.5 py-1 text-[12px] font-medium text-[var(--background)]";
  return (
    <div className="mx-4 mt-3 flex shrink-0 items-center gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-[13px] shadow-sm" data-testid="llm-guidance-bar">
      <span className="min-w-0 flex-1 text-[var(--foreground)]">{t("尚未连接模型")}</span>
      {onConnect ? (
        <button type="button" disabled={busy} onClick={onConnect} className={actionClass}>{t("Connect")}</button>
      ) : (
        <Link href={scopedUrl("/settings/llm")} className={actionClass}>{t("去配置")}</Link>
      )}
      <Link href={scopedUrl("/studio?examples=1")} className="shrink-0 rounded-lg px-2.5 py-1 text-[12px] text-[var(--muted-foreground)] hover:bg-[var(--muted)]">
        {t("先看示例")}
      </Link>
    </div>
  );
}

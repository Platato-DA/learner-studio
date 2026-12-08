// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { Suspense, useEffect } from "react";
import { useOnlineStatus } from "@/hooks/useOnlineStatus";
import { usePathname, useSearchParams } from "next/navigation";
import { STUDIO_ROUTE_CHANGED } from "@/hooks/useCloseOnNavigation";
import { useAppShell } from "@/context/AppShellContext";
import { I18nProvider } from "./I18nProvider";

function RouteChangeSignal() {
  const path = usePathname();
  const query = useSearchParams()?.toString();
  useEffect(() => {
    window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED));
  }, [path, query]);
  return null;
}

export function I18nClientBridge({ children }: { children: React.ReactNode }) {
  const { language, languageReady } = useAppShell();

  const online = useOnlineStatus();

  return (
    <I18nProvider language={language} enabled={languageReady}>
      <Suspense fallback={null}><RouteChangeSignal /></Suspense>
      {!online && <p role="status" data-studio-offline className="flex h-10 items-center justify-center border-b border-[var(--border)] bg-[var(--card)] px-2 text-center text-sm text-[var(--foreground)]">
        {language === "zh" ? "当前离线，联网后可重试。" : "You’re offline. Reconnect to try again."}
      </p>}
      {children}
    </I18nProvider>
  );
}

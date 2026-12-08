// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useParams, usePathname, useRouter } from "next/navigation";
import { useMemo } from "react";

export function routeSessionId(value: string | undefined): string | null {
  const normalized = value?.trim() ?? "";
  return normalized || null;
}

export function shouldRevalidateCachedSession(input: {
  routeSessionId: string | null;
  selectedSessionId: string | null;
  hasCachedMessages: boolean;
  isStreaming: boolean;
}): boolean {
  return Boolean(
    input.routeSessionId &&
    input.hasCachedMessages &&
    !input.isStreaming &&
    input.routeSessionId === input.selectedSessionId,
  );
}

export function useChatRouteSession() {
  const params = useParams<{ sessionId?: string }>();
  const router = useRouter();
  const pathname = usePathname();
  const sessionId = useMemo(
    () => {
      const match = pathname?.match(/^\/chat\/([^/]+)\/?$/);
      if (match) {
        try { return routeSessionId(decodeURIComponent(match[1])); } catch { return null; }
      }
      return routeSessionId(params.sessionId);
    },
    [params.sessionId, pathname],
  );
  return { router, sessionId };
}

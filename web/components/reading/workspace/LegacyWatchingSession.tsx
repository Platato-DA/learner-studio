// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { READING_HOME } from "@/lib/learning-routes";
import { sessionRoute } from "@/lib/mastery-session";
import { migrateWatchingSession } from "@/lib/session-api";
import { scopedUrl } from "@/lib/workspace-scope";
import { isApiError } from "@/shared/api/errors";

function failureKind(error: unknown) {
  if (isApiError(error)) {
    switch (error.status) {
      case 404: return "missing";
      case 401: return "signIn";
      case 403: return "forbidden";
      case 409: return "preserved";
    }
  }
  return "temporary";
}

export default function LegacyWatchingSession({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const { t } = useTranslation();
  const [failure, setFailure] = useState<{ sessionId: string; kind: ReturnType<typeof failureKind> }>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    migrateWatchingSession(sessionId)
      .then(session => {
        if (!active) return;
        router.replace(sessionRoute({
          ...session,
          message_count: session.messages.length,
          last_message: session.messages.at(-1)?.content ?? "",
        }), { scroll: false });
      })
      .catch((error: unknown) => {
        if (active) setFailure({ sessionId, kind: failureKind(error) });
      });
    return () => { active = false; };
  }, [sessionId, router, attempt]);

  const kind = failure?.sessionId === sessionId ? failure.kind : undefined;
  if (!kind) return <p className="p-6 text-sm" role="status">{t("Loading…")}</p>;

  const messages = {
    missing: t("Viewing session not found."),
    signIn: t("Sign in to your account"),
    forbidden: t("You do not have permission to open this conversation."),
    preserved: t("Reading could not open this video. Your original conversation is saved."),
    temporary: t("This viewing session could not be opened. Please try again."),
  };
  return (
    <div className="p-6 text-sm">
      <p role="alert">{messages[kind]}</p>
      <div className="mt-2 flex flex-wrap items-center gap-4">
        {(kind === "temporary" || kind === "preserved") && (
          <button type="button" className="min-h-11 underline" onClick={() => {
            setFailure(undefined);
            setAttempt(value => value + 1);
          }}>
            {t("Retry")}
          </button>
        )}
        <Link href={scopedUrl(READING_HOME)} className="inline-flex min-h-11 items-center underline">
          {t("Back to Reading")}
        </Link>
      </div>
    </div>
  );
}

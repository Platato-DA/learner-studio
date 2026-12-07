// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { ListChecks, Loader2, Sparkles, Square, Volume2 } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { useReadingActions } from "@/components/reading/reading-actions-context";
import { useWorkspaceMenuSection, type WorkspaceMenuItem } from "@/components/reading/workspace-menu-context";
import Tooltip from "@/shared/ui/Tooltip";

const READ_ALOUD_KEY = "read_aloud:read";

/**
 * Read-aloud as one header toggle: speaker to start, square to stop.
 *
 * It used to be a chip in the action strip that, once pressed, grew a second
 * "Reading aloud ■" band above the page — two rows of chrome for one on/off
 * state. Younger learners keep the big button in their own toolbar, so this
 * one steps aside for them rather than offering the same thing twice.
 */
export function ReadAloudButton({ disabled }: { disabled?: boolean }) {
  const { t } = useTranslation();
  const shared = useReadingActions();
  const entry = shared?.actions.find((row) => row.key === READ_ALOUD_KEY);
  if (!shared || !entry || shared.ageMode !== "default") return null;

  const busy = shared.busyKey === READ_ALOUD_KEY;
  const label = shared.speaking
    ? t("Stop reading aloud")
    : t("Read this page aloud");
  return (
    <Tooltip label={label}>
      <button
        type="button"
        disabled={disabled || busy}
        onClick={() =>
          shared.speaking ? shared.stopSpeaking() : void shared.run(entry)
        }
        aria-label={label}
        aria-pressed={shared.speaking}
        className={`flex size-8 shrink-0 items-center justify-center rounded-md transition-colors hover:bg-[var(--muted)] disabled:cursor-not-allowed disabled:opacity-40 ${
          shared.speaking
            ? "text-[var(--primary)]"
            : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
        }`}
      >
        {busy ? (
          <Loader2 size={14} className="animate-spin" />
        ) : shared.speaking ? (
          <Square size={11} fill="currentColor" />
        ) : (
          <Volume2 size={14} />
        )}
      </button>
    </Tooltip>
  );
}

/**
 * Keep one predictable quiz shortcut on wide screens. Installed actions
 * share the workspace disclosure so adding extensions cannot crowd the bar.
 *
 * "Quiz me" is a quiz turn in the reading conversation (`onQuiz`); anything
 * else here is an installed extension, whose answer lands as a card.
 */
export function PageToolButtons({
  available,
  disabled,
  onQuiz,
}: {
  available: boolean;
  disabled?: boolean;
  onQuiz: () => void;
}) {
  const { t } = useTranslation();
  const shared = useReadingActions();
  const actions = shared?.actions;
  const busyKey = shared?.busyKey;
  const run = shared?.run;
  const eligible = available && shared?.ageMode === "default";
  const menuItems = useMemo<WorkspaceMenuItem[] | null>(() => {
    if (!eligible || !actions || !run) return null;
    const extensions = actions
      .filter(entry => !entry.needsSelection && entry.key !== READ_ALOUD_KEY)
      .map(entry => ({
        key: entry.key,
        icon: Sparkles,
        label: entry.label,
        disabled: disabled || Boolean(busyKey),
        spinning: busyKey === entry.key,
        onSelect: () => void run(entry),
      }));
    return [{
      key: "quiz-page",
      icon: ListChecks,
      label: t("Quiz me on this page"),
      disabled,
      mobileOnly: true,
      onSelect: onQuiz,
    }, ...extensions];
  }, [actions, busyKey, disabled, eligible, onQuiz, run, t]);
  useWorkspaceMenuSection("page", menuItems);

  if (!eligible) return null;
  return (
    <Tooltip label={t("Quiz me on this page")}>
      <button
        type="button"
        disabled={disabled}
        onClick={onQuiz}
        aria-label={t("Quiz me on this page")}
        className="hidden size-8 shrink-0 items-center justify-center rounded-md text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)] disabled:opacity-40 md:flex"
      >
        <ListChecks size={14} />
      </button>
    </Tooltip>
  );
}

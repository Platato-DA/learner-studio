"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { CourseQuizCard } from "@/features/chat/messages/CourseQuizCard";
import { useWorkbenchCopy } from "@/features/learner-studio/workbench-copy";

const chipClass =
  "inline-flex h-7 items-center rounded-full border border-[var(--border)] px-2.5 text-[11.5px] leading-none text-[var(--muted-foreground)] transition-colors hover:border-[var(--ring)] hover:bg-[var(--muted)]/60 hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:pointer-events-none disabled:opacity-50";

/**
 * The three things a stuck student actually asks, one tap away from the field.
 *
 * A chip only writes the question into the composer: the send stays the
 * student's. They are hidden when the conversation is not bound to a course —
 * "this" would have nothing to point at — and while a reply is streaming, where
 * a question would land behind an answer that is still arriving. "Test me" is
 * the exception: a graded card cannot ride the composer, so it opens the
 * practice surface itself.
 */
export function CourseFollowUpChips({
  courseId,
  isStreaming,
  onPrefill,
  generalKnowledge = false,
  onDiagram,
}: {
  courseId?: string;
  isStreaming: boolean;
  onPrefill: (text: string) => void;
  generalKnowledge?: boolean;
  onDiagram?: () => void;
}) {
  const { t } = useTranslation();
  const copy = useWorkbenchCopy();
  const [quizOpen, setQuizOpen] = useState(false);
  if (!courseId || isStreaming) return null;

  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5 px-4 pt-2.5">
        <button
          type="button"
          onClick={() => onPrefill(t("Explain this another way."))}
          className={chipClass}
        >
          {t("Explain it another way")}
        </button>
        <button
          type="button"
          onClick={() => onPrefill(t("Give me an example of this."))}
          className={chipClass}
        >
          {t("Give an example")}
        </button>
        <button type="button" onClick={() => generalKnowledge ? onPrefill(copy.practicePrompt) : setQuizOpen(true)} className={chipClass}>
          {t("Test me")}
        </button>
        {onDiagram && <button type="button" onClick={onDiagram} className={chipClass}>{copy.diagram}</button>}
      </div>
      {quizOpen ? <CourseQuizCard courseId={courseId} onClose={() => setQuizOpen(false)} /> : null}
    </>
  );
}

export default CourseFollowUpChips;

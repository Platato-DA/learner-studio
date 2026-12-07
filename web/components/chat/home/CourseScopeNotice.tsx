"use client";

import { School } from "lucide-react";
import { useTranslation } from "react-i18next";

import { CoursePill } from "@/components/chat/home/CoursePill";
import type { StudyCourse } from "@/lib/courses-api";

/**
 * Honest scope marker for a chat that is not bound to a course.
 *
 * A course binding is what lets the tutor cite course material; without one the
 * answer is general knowledge. Showing that as a quiet label let learners read
 * "course-grounded" into an answer that never was — so the unbound state is
 * stated in words, next to the picker. `unavailable` tells the learner to
 * choose a different course before sending. The toolbar names a bound course.
 */
export function CourseScopeNotice({
  courses,
  courseId,
  onSelect,
  unavailable = false,
}: {
  courses: StudyCourse[];
  courseId?: string;
  onSelect?: (courseId: string) => void;
  unavailable?: boolean;
}) {
  const { t } = useTranslation();
  if (courseId && !unavailable) return null;

  return (
    <div
      role="note"
      data-course-scope={unavailable ? "unavailable" : "general"}
      className="relative mx-3 mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-[var(--border)]/70 bg-[var(--muted)]/35 px-3 py-2"
    >
      <School
        size={14}
        strokeWidth={1.8}
        className="shrink-0 text-[var(--muted-foreground)]"
        aria-hidden
      />
      <span className="min-w-0 flex-1 text-[12px] leading-5 text-[var(--muted-foreground)]">
        {unavailable
          ? t("This course is unavailable. Choose a course to continue.")
          : t("General chat — answers won't cite any course material.")}
      </span>
      {onSelect && <CoursePill
        courses={courses}
        courseId=""
        onSelect={onSelect}
        needsCourse
        align="end"
      />}
    </div>
  );
}

export default CourseScopeNotice;

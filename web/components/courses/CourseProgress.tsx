// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { READING_HOME, readingCollectionRoute } from "@/lib/learning-routes";

import Link from "next/link";
import {
  ClipboardList,
  NotebookPen,
  ScrollText,
} from "lucide-react";
import { useTranslation } from "react-i18next";

import type { CourseState } from "@/lib/courses-api";
import { scopedUrl } from "@/lib/workspace-scope";

/**
 * Where this course stands, as four entry points that carry their own numbers.
 *
 * These replaced four bare shortcuts that linked to the global notebook,
 * question bank, and mastery-path surfaces with no course scope at all — the
 * page promised "this course's three things" and delivered site-wide
 * navigation. Every figure below comes from `GET /api/courses/{id}/state`,
 * which counts only what this course references or produced, and every link
 * carries the course through so the destination can scope itself too.
 *
 * A section with nothing in it still renders, saying what would put something
 * there. A tile that disappears when empty takes the way to fix that with it.
 */
export default function CourseProgress({
  state,
  courseId,
}: {
  state: CourseState | null;
  courseId: string;
}) {
  const { t } = useTranslation();
  const course = encodeURIComponent(courseId);

  const bank = state?.question_bank;
  const weakCategory = bank?.weak_categories?.[0];

  const workspaces = state?.reading.workspaces ?? [];
  const materials = workspaces.reduce(
    (sum, workspace) => sum + workspace.materials,
    0,
  );

  const notebooks = (state?.resources ?? []).filter(
    (resource) => resource.kind === "notebook",
  );

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <Tile
        href={`/learning/practice?course=${course}`}
        icon={ClipboardList}
        label={t("Question Bank")}
        value={bank && bank.total > 0 ? String(bank.wrong) : "—"}
        detail={
          bank && bank.total > 0
            ? weakCategory
              ? t("wrong of {{total}} · weakest {{name}}", {
                  total: bank.total,
                  name: weakCategory.name,
                })
              : t("wrong of {{total}}", { total: bank.total })
            : t("Questions you get wrong land here")
        }
      />
      <Tile
        href={
          workspaces.length === 1
            ? readingCollectionRoute(workspaces[0].workspace_id)
            : `${READING_HOME}?course=${course}`
        }
        icon={ScrollText}
        label={t("Immersive Reading")}
        value={materials > 0 ? String(materials) : "—"}
        detail={
          materials > 0
            ? t("{{count}} materials open", { count: materials })
            : t("Attach a reading workspace to read alongside the tutor")
        }
      />
      <Tile
        href={`/notebooks?course=${course}`}
        icon={NotebookPen}
        label={t("Notebooks")}
        value={notebooks.length > 0 ? String(notebooks.length) : "—"}
        detail={
          notebooks.length > 0
            ? notebooks[0].label
            : t("Attach a notebook to keep this course's notes together")
        }
      />
    </div>
  );
}

function Tile({
  href,
  icon: Icon,
  label,
  value,
  detail,
}: {
  href: string;
  icon: typeof ClipboardList;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <Link
      href={scopedUrl(href)}
      className="group rounded-xl border border-[var(--border)] bg-[var(--card)] p-3.5 transition-all duration-150 hover:-translate-y-0.5 hover:border-[var(--foreground)]/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
    >
      <div className="flex items-center gap-2 text-[var(--muted-foreground)]">
        <Icon size={14} strokeWidth={1.7} />
        <span className="text-[11.5px]">{label}</span>
      </div>
      <p className="mt-2 font-serif text-[20px] font-semibold leading-none text-[var(--foreground)]">
        {value}
      </p>
      <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-[var(--muted-foreground)]">
        {detail}
      </p>
    </Link>
  );
}

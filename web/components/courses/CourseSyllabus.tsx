// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Tooltip from "@/shared/ui/Tooltip";
import { useEffect, useRef, useState } from "react";
import { Check, FileUp, ListTree, Pencil, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { CourseState, SyllabusUnit } from "@/lib/courses-api";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";
import { StudioEvidenceBadge } from "@/features/learner-studio/StudioUI";

/**
 * What this course is supposed to cover, and how much of it is done.
 *
 * This is the denominator. Everything else on the page counts things the
 * learner has produced — questions answered, modules passed, pages read — and
 * none of it answers "out of how much?". A syllabus is the only place that can.
 *
 * `covered` is a checkbox, never a computation. Matching a unit's topics
 * against mastered knowledge points would be a guess presented as a progress
 * bar, and a progress bar that guesses is worse than none. What the page does
 * instead is put the evidence next to the box — how many wrong questions still
 * sit under this unit's topics — and let the learner decide.
 *
 * Units arrive two ways: typed or pasted into the manual editor (one line per
 * unit, `source: "manual"`), or imported from an outline file as a preview the
 * learner edits before confirming (`source: "imported"`). A unit that keeps its
 * `id` through a rewrite keeps its `covered` flag — and, server-side, any
 * weight/exam_date/source the rewrite does not mention.
 */

const TOPIC_SEPARATOR = "|";

/** What the editor sends upward; the server fills in ids and merges fields. */
export interface SyllabusUnitInput {
  id?: string;
  title: string;
  topics: string[];
  weight?: number | null;
  exam_date?: string;
  source?: string;
}

type UnitRow = SyllabusUnit & {
  weight?: number | null;
  exam_date?: string;
  source?: string;
  /** Evidence, not a verdict: wrong questions matching this unit's topics. */
  wrong_questions: number;
};

function unitsToText(units: UnitRow[]): string {
  return units
    .map((unit) => {
      let line = unit.title;
      if (unit.topics.length > 0) line += ` ${TOPIC_SEPARATOR} ${unit.topics.join(", ")}`;
      if (unit.weight !== null && unit.weight !== undefined) line += ` ${TOPIC_SEPARATOR} w${unit.weight}`;
      if (unit.exam_date) line += ` ${TOPIC_SEPARATOR} ${unit.exam_date}`;
      return line;
    })
    .join("\n");
}

const DATE_SEGMENT = /^\d{4}-\d{2}(?:-\d{2})?$/;
const WEIGHT_SEGMENT = /^(?:w(?:eight)?|权重)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*%?$/i;
const EXAM_SEGMENT = /^(?:exam|date|考试)\s*[:=]?\s*(\d{4}-\d{2}(?:-\d{2})?)$/i;

/**
 * One line per unit: `Title | topics, comma separated | w40 | 2026-12-15`.
 * Segments after the title are topics unless they name a weight or an exam
 * date, so pasted outlines and hand-written lines share one grammar.
 */
function parseOutlineText(
  text: string,
  existing: UnitRow[],
): SyllabusUnitInput[] {
  const byTitle = new Map(
    existing.map((unit) => [unit.title.trim().toLowerCase(), unit]),
  );
  const units: SyllabusUnitInput[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const segments = line.split(TOPIC_SEPARATOR).map((part) => part.trim());
    const title = segments.shift() ?? "";
    if (!title) continue;
    const topics: string[] = [];
    let weight: number | null | undefined;
    let exam_date: string | undefined;
    for (const segment of segments) {
      if (!segment) continue;
      const weightMatch = WEIGHT_SEGMENT.exec(segment);
      if (weightMatch) {
        const parsed = Number.parseFloat(weightMatch[1]);
        weight = Number.isFinite(parsed) ? Math.min(100, Math.max(0, parsed)) : null;
        continue;
      }
      const examMatch = EXAM_SEGMENT.exec(segment);
      if (examMatch || DATE_SEGMENT.test(segment)) {
        exam_date = examMatch ? examMatch[1] : segment;
        continue;
      }
      topics.push(
        ...segment
          .split(",")
          .map((topic) => topic.trim())
          .filter(Boolean),
      );
    }
    const previous = byTitle.get(title.toLowerCase());
    const unit: SyllabusUnitInput = {
      ...(previous ? { id: previous.id } : {}),
      title,
      topics,
    };
    if (weight !== undefined) unit.weight = weight;
    if (exam_date !== undefined) unit.exam_date = exam_date;
    units.push(unit);
  }
  return units;
}

export default function CourseSyllabus({
  state,
  onSave,
  onToggle,
  isGoal = false,
}: {
  isGoal?: boolean;
  state: CourseState | null;
  onSave: (units: SyllabusUnitInput[]) => Promise<void>;
  onToggle: (unitId: string, covered: boolean) => Promise<void>;
}) {
  const { t } = useTranslation();
  const { copy } = useSpaceCopy();
  // The aggregate may predate this section on an older backend; an absent
  // syllabus reads the same as an empty one.
  const syllabus = state?.syllabus ?? {
    total: 0,
    covered: 0,
    next: null,
    units: [],
  };
  const units = (syllabus.units ?? []) as UnitRow[];

  const [mode, setMode] = useState<"read" | "edit" | "import">("read");
  const [draft, setDraft] = useState("");
  const [importText, setImportText] = useState("");
  const [preview, setPreview] = useState<SyllabusUnitInput[] | null>(null);
  const [saving, setSaving] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (mode === "read") {
      setDraft(unitsToText(units));
      setPreview(null);
      setImportText("");
    }
    // Re-seeding while an editor is open would discard what is being typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, syllabus.total, syllabus.covered]);

  const saveManual = async () => {
    setSaving(true);
    try {
      // Units matched to existing ids leave `source` out so a rewrite does not
      // relabel imported rows; brand-new lines default to manual entry.
      await onSave(
        parseOutlineText(draft, units).map((unit) =>
          unit.id ? unit : { ...unit, source: "manual" },
        ),
      );
      setMode("read");
    } finally {
      setSaving(false);
    }
  };

  const confirmImport = async () => {
    if (!preview) return;
    setSaving(true);
    try {
      await onSave(preview.map((unit) => ({ ...unit, source: "imported" })));
      setMode("read");
    } finally {
      setSaving(false);
    }
  };

  const pickFile = async (file: File | undefined) => {
    if (!file) return;
    const text = await file.text().catch(() => "");
    if (text) setImportText(text);
    if (fileRef.current) fileRef.current.value = "";
  };

  const patchPreview = (index: number, patch: Partial<SyllabusUnitInput>) =>
    setPreview((rows) =>
      rows?.map((row, at) => (at === index ? { ...row, ...patch } : row)) ?? rows,
    );

  const percent =
    syllabus.total > 0
      ? Math.round((syllabus.covered / syllabus.total) * 100)
      : 0;

  const editing = mode !== "read";

  return (
    <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4">
      <div className="flex items-baseline justify-between gap-4">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 font-serif text-[16px] font-semibold text-[var(--foreground)]">
            <ListTree size={15} strokeWidth={1.7} />
            {isGoal ? copy("学习路线", "Learning roadmap") : t("Syllabus")}
          </h2>
          <p className="mt-0.5 text-[11.5px] leading-relaxed text-[var(--muted-foreground)]">
            {syllabus.total > 0
              ? t("{{covered}} of {{total}} units covered", {
                  covered: syllabus.covered,
                  total: syllabus.total,
                })
              : isGoal ? copy("用单元记下你打算学什么。", "Record what you plan to study as units.")
              : t("What this course should cover. Without it, progress has no denominator.")}
          </p>
        </div>
        <div className="flex shrink-0 gap-1.5">
          {mode === "read" ? (
            <button
              type="button"
              onClick={() => setMode("import")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/50"
            >
              <FileUp size={12} />
              {t("learner.syllabus.import")}
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => setMode(editing ? "read" : "edit")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/50"
          >
            {editing ? <X size={12} /> : <Pencil size={12} />}
            {editing
              ? t("Cancel")
              : syllabus.total > 0
                ? t("Edit")
                : t("Add")}
          </button>
        </div>
      </div>

      {syllabus.total > 0 && !editing ? (
        <div
          className="mt-3 h-1 overflow-hidden rounded-full bg-[var(--muted)]"
          role="progressbar"
          aria-valuenow={percent}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div
            className="h-full rounded-full bg-[var(--foreground)]/45 transition-[width] duration-300"
            style={{ width: `${percent}%` }}
          />
        </div>
      ) : null}

      {mode === "edit" ? (
        <div className="mt-3">
          <textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={8}
            placeholder={t(
              "One unit per line. Add keywords after a | so DeepTutor can tell which questions belong to it:\n\nProcesses and threads | context switch, scheduling\nVirtual memory | address translation, page replacement",
            )}
            className="w-full resize-y rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2.5 font-mono text-[12px] leading-relaxed text-[var(--foreground)] outline-none transition-colors focus:border-[var(--ring)]"
          />
          <p className="mt-1.5 text-[10.5px] leading-relaxed text-[var(--muted-foreground)]">
            {t("learner.syllabus.manualHint")}
          </p>
          <div className="mt-2 flex justify-end">
            <button
              type="button"
              onClick={saveManual}
              disabled={saving}
              className="rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-[11.5px] font-medium text-[var(--background)] transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              {saving ? t("Saving") : t("Save")}
            </button>
          </div>
        </div>
      ) : null}

      {mode === "import" ? (
        <div className="mt-3">
          {preview === null ? (
            <>
              <textarea
                value={importText}
                onChange={(event) => setImportText(event.target.value)}
                rows={8}
                placeholder={t("learner.syllabus.importHint")}
                className="w-full resize-y rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2.5 font-mono text-[12px] leading-relaxed text-[var(--foreground)] outline-none transition-colors focus:border-[var(--ring)]"
              />
              <p className="mt-1.5 text-[10.5px] leading-relaxed text-[var(--muted-foreground)]">
                {t("learner.syllabus.manualHint")}
              </p>
              <div className="mt-2 flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/50"
                >
                  <FileUp size={12} />
                  {t("learner.syllabus.fromFile")}
                </button>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".txt,.md,.markdown,.csv"
                  className="sr-only"
                  onChange={(event) => void pickFile(event.target.files?.[0])}
                />
                <button
                  type="button"
                  onClick={() => setPreview(parseOutlineText(importText, units))}
                  disabled={!importText.trim()}
                  className="rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-[11.5px] font-medium text-[var(--background)] transition-opacity hover:opacity-90 disabled:opacity-50"
                >
                  {t("learner.syllabus.preview")}
                </button>
              </div>
            </>
          ) : preview.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border)] px-3 py-4 text-center text-[11.5px] text-[var(--muted-foreground)]">
              {t("learner.syllabus.parsedEmpty")}
              <div className="mt-2">
                <button
                  type="button"
                  onClick={() => setPreview(null)}
                  className="rounded-lg border border-[var(--border)] px-2.5 py-1.5 text-[11.5px] font-medium hover:bg-[var(--muted)]/50"
                >
                  {t("learner.syllabus.backToText")}
                </button>
              </div>
            </div>
          ) : (
            <>
              <ul className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
                {preview.map((unit, index) => (
                  <li
                    key={unit.id ?? `new-${index}`}
                    className="flex flex-wrap items-center gap-1.5 rounded-xl border border-[var(--border)] px-2.5 py-2"
                  >
                    <input
                      value={unit.title}
                      onChange={(event) =>
                        patchPreview(index, { title: event.target.value })
                      }
                      placeholder={t("learner.syllabus.fieldTitle")}
                      className="min-w-40 flex-1 rounded-lg border border-transparent bg-[var(--background)] px-2 py-1 text-[12px] text-[var(--foreground)] outline-none focus:border-[var(--ring)]"
                    />
                    <input
                      value={unit.topics.join(", ")}
                      onChange={(event) =>
                        patchPreview(index, {
                          topics: event.target.value
                            .split(",")
                            .map((topic) => topic.trim())
                            .filter(Boolean),
                        })
                      }
                      placeholder={t("learner.syllabus.topics")}
                      className="min-w-32 flex-1 rounded-lg border border-transparent bg-[var(--background)] px-2 py-1 text-[11px] text-[var(--muted-foreground)] outline-none focus:border-[var(--ring)]"
                    />
                    <input
                      value={unit.weight ?? ""}
                      onChange={(event) =>
                        patchPreview(index, {
                          weight:
                            event.target.value.trim() === ""
                              ? null
                              : Math.min(
                                  100,
                                  Math.max(
                                    0,
                                    Number.parseFloat(event.target.value) || 0,
                                  ),
                                ),
                        })
                      }
                      placeholder={t("learner.syllabus.weight")}
                      inputMode="decimal"
                      className="w-16 rounded-lg border border-transparent bg-[var(--background)] px-2 py-1 text-right text-[11px] tabular-nums text-[var(--muted-foreground)] outline-none focus:border-[var(--ring)]"
                    />
                    <input
                      value={unit.exam_date ?? ""}
                      onChange={(event) =>
                        patchPreview(index, { exam_date: event.target.value })
                      }
                      placeholder={t("YYYY-MM-DD")}
                      inputMode="numeric"
                      className="w-24 rounded-lg border border-transparent bg-[var(--background)] px-2 py-1 text-[11px] tabular-nums text-[var(--muted-foreground)] outline-none focus:border-[var(--ring)]"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setPreview((rows) =>
                          rows?.filter((_, at) => at !== index) ?? rows,
                        )
                      }
                      aria-label={t("learner.syllabus.removeUnit")}
                      className="rounded-lg p-1 text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)]/50"
                    >
                      <X size={12} />
                    </button>
                  </li>
                ))}
              </ul>
              <div className="mt-2 flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => setPreview(null)}
                  className="rounded-lg border border-[var(--border)] px-2.5 py-1.5 text-[11.5px] font-medium hover:bg-[var(--muted)]/50"
                >
                  {t("learner.syllabus.backToText")}
                </button>
                <button
                  type="button"
                  onClick={confirmImport}
                  disabled={saving}
                  className="rounded-lg bg-[var(--foreground)] px-3 py-1.5 text-[11.5px] font-medium text-[var(--background)] transition-opacity hover:opacity-90 disabled:opacity-50"
                >
                  {saving
                    ? t("Saving")
                    : t("learner.syllabus.importAction", {
                        count: preview.length,
                      })}
                </button>
              </div>
            </>
          )}
        </div>
      ) : null}

      {!editing && units.length === 0 ? (
        <p className="mt-3 rounded-xl border border-dashed border-[var(--border)] px-3 py-4 text-center text-[11.5px] text-[var(--muted-foreground)]">
          {t(
            "Paste the course outline and every number on this page gains a denominator.",
          )}
        </p>
      ) : null}

      {!editing && units.length > 0 ? (
        <ul className="mt-3 space-y-0.5">
          {units.map((unit) => {
            const isNext = syllabus.next?.id === unit.id;
            return (
              <li key={unit.id}>
                <label
                  className={`flex cursor-pointer items-start gap-2.5 rounded-lg px-2 py-1.5 transition-colors hover:bg-[var(--muted)]/40 ${
                    isNext ? "bg-[var(--muted)]/30" : ""
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={unit.covered}
                    onChange={(event) =>
                      void onToggle(unit.id, event.target.checked)
                    }
                    className="sr-only"
                  />
                  <span
                    aria-hidden
                    className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                      unit.covered
                        ? "border-[var(--foreground)] bg-[var(--foreground)] text-[var(--background)]"
                        : "border-[var(--border)]"
                    }`}
                  >
                    {unit.covered ? <Check size={11} strokeWidth={3} /> : null}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span
                      className={`block text-[12.5px] ${
                        unit.covered
                          ? "text-[var(--muted-foreground)] line-through"
                          : "text-[var(--foreground)]"
                      }`}
                    >
                      {unit.position + 1}. {unit.title}
                    </span>
                    {unit.topics.length > 0 ? (
                      <span className="mt-0.5 block truncate text-[10.5px] text-[var(--muted-foreground)]/80">
                        {unit.topics.join(" · ")}
                      </span>
                    ) : null}
                  </span>
                  <span className="mt-0.5 flex shrink-0 items-center gap-1.5">
                    {unit.weight !== null && unit.weight !== undefined ? (
                      <span
                        className="rounded-full bg-[var(--muted)]/60 px-2 py-0.5 text-[10px] tabular-nums text-[var(--muted-foreground)]"
                        title={t("learner.syllabus.weight")}
                      >
                        {t("learner.syllabus.weightBadge", {
                          weight: unit.weight,
                        })}
                      </span>
                    ) : null}
                    {unit.exam_date ? (
                      <span
                        className="rounded-full bg-[var(--muted)]/60 px-2 py-0.5 text-[10px] tabular-nums text-[var(--muted-foreground)]"
                        title={t("learner.syllabus.examDate")}
                      >
                        {unit.exam_date}
                      </span>
                    ) : null}
                    {unit.source === "imported" ? (
                      <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[10px] text-[var(--muted-foreground)]">
                        {t("learner.syllabus.sourceImported")}
                      </span>
                    ) : null}
                    {unit.source === "ai_suggestion" && <StudioEvidenceBadge level="generated">{copy("AI 建议", "AI suggestion")}</StudioEvidenceBadge>}
                    {unit.wrong_questions > 0 ? (
                      <Tooltip
                        label={t(
                          "Evidence, not a verdict — you decide whether this unit is done.",
                        )}
                        side="top"
                      >
                        <span className="text-[10.5px] text-[var(--muted-foreground)]">
                          {t("{{count}} wrong", { count: unit.wrong_questions })}
                        </span>
                      </Tooltip>
                    ) : null}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

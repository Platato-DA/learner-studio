// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useEffect, useRef, useState } from "react";
import { BookOpen } from "lucide-react";
import { useTranslation } from "react-i18next";
import Modal from "@/components/common/Modal";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { DEFAULT_COURSE_COLORS, type StudyCourse, type StudySpaceInput, type StudySpaceKind, type SubjectFamily } from "@/lib/courses-api";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";

export type CourseDialogInput = StudySpaceInput & Required<Pick<StudySpaceInput,
  "description" | "color" | "default_capability" | "default_persona"
>>;

interface CourseDialogProps {
  open: boolean;
  course?: StudyCourse | null;
  kind?: StudySpaceKind;
  initialName?: string;
  onClose: () => void;
  onSave: (input: CourseDialogInput) => Promise<void>;
}

/**
 * Modes a course may open its conversations in.
 *
 * Not every capability: a course sets the *starting posture* for studying this
 * subject, and "start every conversation in Visualize" is not a posture anyone
 * holds. The learner can still switch to anything once inside.
 */
const DEFAULT_CAPABILITIES: { value: string; label: string }[] = [
  { value: "", label: "Chat" },
  { value: "course_study", label: "Course Study" },
];

export default function CourseDialog({
  open,
  course,
  kind,
  initialName = "",
  onClose,
  onSave,
}: CourseDialogProps) {
  const { t } = useTranslation();
  const { copy } = useSpaceCopy();
  const spaceKind = course?.kind ?? kind ?? "course";
  const isGoal = spaceKind === "goal";
  const [name, setName] = useState("");
  const nameInput = useRef<HTMLInputElement>(null);
  const nameLength = Array.from(name).length;
  const [description, setDescription] = useState("");
  const [subjectFamily, setSubjectFamily] = useState<SubjectFamily | "">("");
  const [goalDescription, setGoalDescription] = useState("");
  const [deadline, setDeadline] = useState("");
  const [weeklyMinutes, setWeeklyMinutes] = useState("");
  const [color, setColor] = useState(DEFAULT_COURSE_COLORS[0]);
  const [defaultCapability, setDefaultCapability] = useState("");
  const [defaultPersona, setDefaultPersona] = useState("");
  const [busy, setBusy] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const dirty = name !== (course?.name ?? initialName) ||
    description !== (course?.description ?? "") ||
    subjectFamily !== (course ? course.subject_family ?? "general" : "") ||
    goalDescription !== (course?.goal?.description ?? "") ||
    deadline !== (course?.goal?.deadline ?? "") ||
    weeklyMinutes !== (course?.goal?.weekly_minutes?.toString() ?? "") ||
    color !== (course?.color ?? DEFAULT_COURSE_COLORS[0]) ||
    defaultCapability !== (course?.default_capability ?? "") ||
    defaultPersona !== (course?.default_persona ?? "");
  function requestClose() {
    if (busy) return;
    if (dirty) setDiscarding(true);
    else onClose();
  }
  function leave() {
    setDiscarding(false);
    onClose();
  }
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setDiscarding(false);
    setName(course?.name ?? initialName);
    setDescription(course?.description ?? "");
    setSubjectFamily(course ? course.subject_family ?? "general" : "");
    setGoalDescription(course?.goal?.description ?? "");
    setDeadline(course?.goal?.deadline ?? "");
    setWeeklyMinutes(course?.goal?.weekly_minutes?.toString() ?? "");
    setColor(course?.color ?? DEFAULT_COURSE_COLORS[0]);
    setDefaultCapability(course?.default_capability ?? "");
    setDefaultPersona(course?.default_persona ?? "");
    setError("");
    const frame = requestAnimationFrame(() => {
      const input = nameInput.current;
      if (input === document.activeElement && input?.value === (course?.name ?? initialName)) input.select();
    });
    return () => cancelAnimationFrame(frame);
  }, [course, initialName, open]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleanName = name.trim();
    if (!cleanName || nameLength > 60 || (isGoal && !goalDescription.trim()) || busy) return;
    setBusy(true);
    setError("");
    try {
      await onSave({
        name: cleanName,
        description: description.trim(),
        color,
        default_capability: defaultCapability,
        default_persona: defaultPersona.trim(),
        kind: spaceKind,
        ...(subjectFamily ? { subject_family: subjectFamily } : {}),
        ...(isGoal ? { goal: {
          description: goalDescription.trim(),
          deadline: deadline || null,
          weekly_minutes: weeklyMinutes ? Number(weeklyMinutes) : null,
        } } : {}),
      });
      onClose();
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : copy("保存失败，请再试一次。", "Couldn't save this space."),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
    <Modal
      isOpen={open}
      onClose={requestClose}
      onNavigateAway={leave}
      suspended={discarding}
      title={isGoal
        ? course ? copy("编辑自学目标", "Edit a self-study goal") : copy("新建自学目标", "Create a self-study goal")
        : course ? t("Edit course") : t("Create a course")}
      titleIcon={<BookOpen size={18} strokeWidth={1.7} />}
      width="sm"
      closeOnBackdrop={false}
      closeButtonDisabled={busy}
      closeOnEscape={!busy}
    >
      <form onSubmit={submit} className="space-y-5 p-5">
        <label className="block">
          <span className="mb-1.5 block text-[12px] font-medium text-[var(--foreground)]">
            {isGoal ? copy("目标名称", "Goal name") : t("Course name")}
          </span>
          <input
            data-autofocus
            value={name}
            ref={nameInput}
            aria-invalid={nameLength > 60 || undefined}
            onFocus={event => event.currentTarget.select()}
            onChange={(event) => setName(event.target.value)}
            placeholder={isGoal ? copy("例如，掌握回归分析", "e.g. Learn regression analysis") : t("e.g. Operating Systems")}
            className="w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2.5 text-[13px] outline-none transition-colors focus:border-[var(--ring)]"
          />
          {nameLength >= 45 && <span aria-live="polite" className={`mt-1 block text-right text-xs tabular-nums ${nameLength > 60 ? 'text-[var(--destructive)]' : 'text-[var(--muted-foreground)]'}`}>
            {nameLength > 60 && copy("请缩短名称至 60 字以内 · ", "Shorten the name to 60 characters · ")}{nameLength}/60
          </span>}
        </label>

        {isGoal && <label className="block">
          <span className="mb-1.5 block text-[12px] font-medium text-[var(--foreground)]">
            {isGoal ? copy("想学到什么？", "What do you want to be able to do?") : t("Description")}
          </span>
          <textarea
            value={isGoal ? goalDescription : description}
            maxLength={isGoal ? 1000 : 300}
            required={isGoal}
            rows={3}
            onChange={(event) => (isGoal ? setGoalDescription : setDescription)(event.target.value)}
            placeholder={isGoal ? copy("例如，能读懂结果并用数据解释模型。", "For example, interpret results and explain a model using data.") : t("What are you learning in this course?")}
            className="w-full resize-none rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2.5 text-[13px] leading-relaxed outline-none transition-colors focus:border-[var(--ring)]"
          />
        </label>}

        {isGoal && <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-xs font-medium">
            {copy("目标日期（可选）", "Target date (optional)")}
            <input type="date" value={deadline} onChange={(event) => setDeadline(event.target.value)}
              className="mt-1 block w-full rounded-xl border border-[var(--border)] bg-[var(--background)] p-2.5 text-sm" />
          </label>
          <label className="block text-xs font-medium">
            {copy("每周学习分钟数（可选）", "Minutes per week (optional)")}
            <input type="number" min={1} max={10080} step={1} value={weeklyMinutes}
              onChange={(event) => setWeeklyMinutes(event.target.value)}
              className="mt-1 block w-full rounded-xl border border-[var(--border)] bg-[var(--background)] p-2.5 text-sm" />
          </label>
        </div>}

        <details className="rounded-xl border border-[var(--border)]/70 px-3 py-2.5" open={Boolean(course)}>
          <summary className="cursor-pointer text-[12px] font-medium text-[var(--muted-foreground)] outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
            {copy("更多选项", "More options")}
          </summary>
          <div className="mt-4 space-y-5">
        {!isGoal && <label className="block text-xs font-medium">
          {t("Description")}
          <textarea value={description} maxLength={300} rows={2}
            onChange={event => setDescription(event.target.value)}
            className="mt-1 block w-full rounded-xl border border-[var(--border)] bg-[var(--background)] p-2.5 text-sm" />
        </label>}
        <label className="block text-xs font-medium">
          {copy("学科包", "Subject pack")}
          <select value={subjectFamily} onChange={(event) => setSubjectFamily(event.target.value as SubjectFamily | "")}
            className="mt-1 block w-full rounded-xl border border-[var(--border)] bg-[var(--background)] p-2.5 text-sm">
            {!course && <option value="">{copy("根据名称和目标建议", "Suggest from name and goal")}</option>}
            <option value="stem">{copy("理工数理", "STEM")}</option>
            <option value="humanities">{copy("文社法商", "Humanities, law and business")}</option>
            <option value="general">{copy("通用", "General")}</option>
          </select>
        </label>

        <fieldset>
          <legend className="mb-2 text-[12px] font-medium text-[var(--foreground)]">
            {t("Book-spine color")}
          </legend>
          <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={t("Book-spine color")}>
            {(DEFAULT_COURSE_COLORS.includes(color) ? DEFAULT_COURSE_COLORS : [...DEFAULT_COURSE_COLORS, color]).map((candidate, index) => (
              <label key={candidate} className="relative flex h-10 w-10 cursor-pointer items-center justify-center">
                <input type="radio" name="course-color" value={candidate}
                  checked={color === candidate} onChange={() => setColor(candidate)}
                  aria-label={copy(["赭橙", "蓝", "绿", "棕", "紫", "玫瑰红"][index] ?? candidate, ["Burnt orange", "Blue", "Green", "Brown", "Purple", "Rose"][index] ?? candidate)}
                  className="peer sr-only" />
                <span aria-hidden className="h-8 w-8 rounded-full border-2 border-transparent peer-checked:border-[var(--foreground)] peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-[var(--ring)]"
                  style={{ backgroundColor: candidate }} />
              </label>
            ))}
          </div>
        </fieldset>

        {/* What a new conversation in this course inherits. Stored on the
            course and applied by the composer when one opens here, so a subject
            that is always studied one way does not have to be set up by hand
            every time. */}
        <fieldset className="border-t border-[var(--border)]/70 pt-4">
          <legend className="pr-2 text-[12px] font-medium text-[var(--foreground)]">
            {t("How conversations here start")}
          </legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1.5 block text-[11.5px] text-[var(--muted-foreground)]">
                {t("Mode")}
              </span>
              <select
                value={defaultCapability}
                onChange={(event) => setDefaultCapability(event.target.value)}
                className="w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-[13px] outline-none transition-colors focus:border-[var(--ring)]"
              >
                {defaultCapability && !DEFAULT_CAPABILITIES.some(option => option.value === defaultCapability) &&
                  <option value={defaultCapability}>{copy("沿用原设置", "Keep previous setting")}</option>}
                {DEFAULT_CAPABILITIES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {t(option.label)}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-1.5 block text-[11.5px] text-[var(--muted-foreground)]">
                {t("Persona")}
              </span>
              <input
                value={defaultPersona}
                maxLength={80}
                onChange={(event) => setDefaultPersona(event.target.value)}
                placeholder={t("Default")}
                className="w-full rounded-xl border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-[13px] outline-none transition-colors focus:border-[var(--ring)]"
              />
            </label>
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--muted-foreground)]">
            {t(
              "Applied when a conversation opens from this course, along with its knowledge bases. You can change any of it once inside.",
            )}
          </p>
        </fieldset>
          </div>
        </details>

        {error ? (
          <p role="alert" className="text-[12px] text-[var(--destructive)]">
            {error}
          </p>
        ) : null}

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={requestClose}
            disabled={busy}
            className="rounded-lg px-3 py-2 text-[13px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] disabled:opacity-50"
          >
            {t("Cancel")}
          </button>
          <button
            type="submit"
            disabled={!name.trim() || nameLength > 60 || (isGoal && !goalDescription.trim()) || busy}
            className="rounded-lg bg-[var(--foreground)] px-4 py-2 text-[13px] font-medium text-[var(--background)] transition-opacity hover:opacity-90 disabled:opacity-40"
          >
            {busy
              ? t("Saving...")
              : course
                ? t("Save changes")
                : isGoal ? copy("创建目标", "Create goal") : t("Create course")}
          </button>
        </div>
      </form>
    </Modal>
    <ConfirmDialog open={open && discarding} title={copy("放弃未保存的更改？", "Discard unsaved changes?")}
      confirmLabel={copy("放弃更改", "Discard changes")} cancelLabel={copy("继续编辑", "Keep editing")}
      onCancel={() => setDiscarding(false)} onConfirm={leave} tone="danger">
      {copy("这次修改尚未保存。", "Your changes have not been saved.")}
    </ConfirmDialog>
    </>
  );
}

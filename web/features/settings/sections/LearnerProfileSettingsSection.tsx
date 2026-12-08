// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useSettings } from "@/features/settings/store/SettingsStore";
import { useStagedSettings } from "@/features/settings/store/useStagedSettings";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  getOwnLearnerProfile,
  type LearnerProfile,
  type ProfileGoal,
} from "@/lib/profile-api";

type TextFieldKey =
  | "age"
  | "grade_level"
  | "curriculum"
  | "language"
  | "reading_level"
  | "explanation_style"
  | "school"
  | "major"
  | "study_year";

const fields: Array<[TextFieldKey, string]> = [
  ["school", "School"],
  ["major", "Major"],
  ["study_year", "Year of study"],
  ["age", "Age"],
  ["grade_level", "Grade level"],
  ["curriculum", "Curriculum"],
  ["language", "Preferred language"],
  ["reading_level", "Reading level"],
  ["explanation_style", "Explanation style"],
];

const emptyGoal: ProfileGoal = { course: "", target: "", exam_date: "" };

export default function LearnerProfileSettingsPage() {
  const { t } = useTranslation();
  const { draftRevision } = useSettings();
  const [live, setLive] = useState<LearnerProfile>({});
  const [profile, setProfile] = useStagedSettings(
    "learner-profile",
    live,
    setLive,
  );
  const [status, setStatus] = useState<"idle" | "loading" | "saved" | "error">(
    "loading",
  );
  const [courseDraft, setCourseDraft] = useState("");

  useEffect(() => {
    void getOwnLearnerProfile()
      .then((value) => {
        setLive(value ?? {});
        setStatus("idle");
      })
      .catch(() => setStatus("error"));
  }, [draftRevision]);

  const courses = profile.enrolled_courses ?? [];
  const goals = profile.goals ?? [];

  const update = (key: TextFieldKey, value: string) => {
    setProfile((current) => ({
      ...current,
      [key]:
        key === "age" ? (value ? Number(value) : undefined) : value || undefined,
    }));
  };

  const addCourse = () => {
    const name = courseDraft.trim();
    if (!name || courses.includes(name)) {
      setCourseDraft("");
      return;
    }
    setProfile((current) => ({
      ...current,
      enrolled_courses: [...(current.enrolled_courses ?? []), name],
    }));
    setCourseDraft("");
  };

  const removeCourse = (name: string) => {
    setProfile((current) => ({
      ...current,
      enrolled_courses: (current.enrolled_courses ?? []).filter(
        (course) => course !== name,
      ),
    }));
  };

  const updateGoal = (index: number, patch: Partial<ProfileGoal>) => {
    setProfile((current) => {
      const next = [...(current.goals ?? [])];
      next[index] = { ...next[index], ...patch };
      return { ...current, goals: next };
    });
  };

  const removeGoal = (index: number) => {
    setProfile((current) => ({
      ...current,
      goals: (current.goals ?? []).filter((_, position) => position !== index),
    }));
  };

  const inputClass =
    "rounded-md border border-[var(--border)] bg-[var(--background)] px-3 py-2";

  return (
    <main className="mx-auto max-w-2xl px-6 py-8">
      <h1 className="text-xl font-semibold">{t("Learner profile")}</h1>
      <p className="mt-1 text-sm text-[var(--muted-foreground)]">
        {t("Personalize explanations and reading support for your account.")}
      </p>
      <div className="mt-6 grid gap-4 sm:grid-cols-2">
        {fields.map(([key, label]) => (
          <label key={key} className="grid gap-1 text-sm">
            <span>{t(label)}</span>
            <input
              disabled={status === "loading"}
              type={key === "age" ? "number" : "text"}
              min={key === "age" ? 3 : undefined}
              max={key === "age" ? 120 : undefined}
              value={
                key === "age"
                  ? (profile.age ?? "")
                  : (profile[key] ?? "")
              }
              onChange={(event) => update(key, event.target.value)}
              className={inputClass}
            />
          </label>
        ))}
      </div>

      <section className="mt-8">
        <h2 className="text-sm font-semibold">{t("Courses this term")}</h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {courses.map((course) => (
            <span
              key={course}
              className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] px-3 py-1 text-sm"
            >
              {course}
              <button
                type="button"
                aria-label={t("Remove {{course}}", { course })}
                onClick={() => removeCourse(course)}
                className="text-[var(--muted-foreground)]"
              >
                ×
              </button>
            </span>
          ))}
        </div>
        <div className="mt-2 flex gap-2">
          <input
            value={courseDraft}
            onChange={(event) => setCourseDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                addCourse();
              }
            }}
            placeholder={t("Course name")}
            aria-label={t("Course name")}
            className={`${inputClass} flex-1`}
          />
          <button
            type="button"
            onClick={addCourse}
            disabled={!courseDraft.trim()}
            className="rounded-md border border-[var(--border)] px-3 py-2 text-sm disabled:opacity-50"
          >
            {t("Add")}
          </button>
        </div>
      </section>

      <section className="mt-8">
        <h2 className="text-sm font-semibold">{t("Goals")}</h2>
        <div className="mt-2 grid gap-3">
          {goals.map((goal, index) => (
            <div
              key={index}
              className="grid gap-2 sm:grid-cols-[1.2fr_1fr_1fr_auto]"
            >
              <input
                value={goal.course ?? ""}
                onChange={(event) =>
                  updateGoal(index, { course: event.target.value })
                }
                placeholder={t("Course")}
                aria-label={t("Course")}
                className={inputClass}
              />
              <input
                value={goal.target ?? ""}
                onChange={(event) =>
                  updateGoal(index, { target: event.target.value })
                }
                placeholder={t("Target")}
                aria-label={t("Target")}
                className={inputClass}
              />
              <input
                type="date"
                value={goal.exam_date ?? ""}
                onChange={(event) =>
                  updateGoal(index, { exam_date: event.target.value })
                }
                aria-label={t("Exam date")}
                className={inputClass}
              />
              <button
                type="button"
                onClick={() => removeGoal(index)}
                aria-label={t("Remove goal")}
                className="rounded-md border border-[var(--border)] px-3 py-2 text-sm"
              >
                ×
              </button>
            </div>
          ))}
        </div>
        <button
          type="button"
          onClick={() =>
            setProfile((current) => ({
              ...current,
              goals: [...(current.goals ?? []), { ...emptyGoal }],
            }))
          }
          className="mt-2 rounded-md border border-[var(--border)] px-3 py-2 text-sm"
        >
          {t("Add goal")}
        </button>
      </section>

      <div className="mt-6 flex items-center gap-3">
        {status === "error" && (
          <span className="text-sm text-red-600">
            {t("Unable to save profile")}
          </span>
        )}
      </div>
    </main>
  );
}

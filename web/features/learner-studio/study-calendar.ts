import type { StudyCourse } from "@/lib/courses-api";
import type { PlanItem, StudyPlan } from "@/lib/study-plan-api";
import type { TaskCard } from "@/lib/task-board-api";

export function localCalendarDay(date: Date): string {
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map((value, index) => String(value).padStart(index === 0 ? 4 : 2, "0"))
    .join("-");
}

// Date-only syllabus entries have no time zone. Local noon also avoids
// clocks that move around midnight during daylight-saving transitions.
export function dateForCalendarDay(day: string): Date {
  return new Date(day + "T12:00:00");
}

export function isCalendarDay(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) && localCalendarDay(dateForCalendarDay(value)) === value;
}

export function calendarDayForDeadline(deadline: string): string {
  if (isCalendarDay(deadline)) return deadline;
  const instant = new Date(deadline);
  return Number.isNaN(instant.getTime()) ? "" : localCalendarDay(instant);
}

export function stepCalendarDay(day: string, amount: number): string {
  const date = dateForCalendarDay(day);
  date.setDate(date.getDate() + amount);
  return localCalendarDay(date);
}

export function stepCalendarMonth(month: string, amount: number): string {
  const date = dateForCalendarDay(month + "-01");
  date.setMonth(date.getMonth() + amount);
  return localCalendarDay(date).slice(0, 7);
}

export function calendarDays(month: string) {
  const first = month + "-01";
  const last = stepCalendarDay(stepCalendarMonth(month, 1) + "-01", -1);
  const padding = (dateForCalendarDay(first).getDay() + 6) % 7;
  return {
    first,
    last,
    leading: padding,
    days: Array.from({ length: Number(last.slice(-2)) }, (_, index) => stepCalendarDay(first, index)),
  };
}

export function moveTaskDeadline(deadline: string, date: string): string {
  if (isCalendarDay(deadline)) return date;
  const from = new Date(deadline);
  const to = dateForCalendarDay(date);
  to.setHours(from.getHours(), from.getMinutes(), from.getSeconds(), from.getMilliseconds());
  return to.toISOString();
}

export function draftKey(item: PlanItem): string {
  return JSON.stringify([item.material_id, item.point_id]);
}

export function draftDateBounds(plan: StudyPlan, localToday: string) {
  // The server's generated date is already in the requested plan timezone.
  const generatedDate = plan.generated_at.slice(0, 10);
  const min = isCalendarDay(generatedDate) ? generatedDate : localToday;
  const beforeExam = plan.exam ? stepCalendarDay(plan.exam.date, -1) : undefined;
  return { min, max: beforeExam && beforeExam < min ? min : beforeExam };
}

export interface CalendarReminder {
  key: string;
  courseId: string;
  title: string;
  subtitle: string;
  date: string;
  kind: "exam" | "goal";
}

export function calendarReminders(courses: StudyCourse[]): CalendarReminder[] {
  const reminders: CalendarReminder[] = [];
  for (const course of courses) {
    for (const unit of course.syllabus) {
      if (!unit.exam_date) continue;
      reminders.push({
        key: course.id + "/" + unit.id, courseId: course.id, title: unit.title,
        subtitle: course.name, date: unit.exam_date, kind: "exam",
      });
    }
    if (course.kind === "goal" && course.goal?.deadline) reminders.push({
      key: course.id + "/goal", courseId: course.id, title: course.name,
      subtitle: "", date: course.goal.deadline, kind: "goal",
    });
  }
  return reminders.sort((a, b) => a.date.localeCompare(b.date));
}

export function calendarOpenTasks(cards: TaskCard[], workspace: string): TaskCard[] {
  return cards.filter(card => (
    (card.workspace_id ?? "") === workspace && card.kind !== "idea" &&
    !card.archived && !card.skipped &&
    card.status !== "done" && card.due_at && calendarDayForDeadline(card.due_at)
  )).sort((a, b) => {
    const left = a.due_at!;
    const right = b.due_at!;
    return calendarDayForDeadline(left).localeCompare(calendarDayForDeadline(right)) ||
      (Date.parse(left) - Date.parse(right)) || a.title.localeCompare(b.title);
  });
}

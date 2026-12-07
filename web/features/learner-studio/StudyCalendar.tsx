"use client";

import { useLocalCalendarDay } from "@/hooks/useLocalCalendarDay";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowUpRight, ChevronLeft, ChevronRight, Stamp } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";

import { studioHref, studioWorkspace } from "@/components/layout/studio-navigation";
import { recoveryPrincipalEpoch } from "@/lib/recovery-principal";
import { getStudyActivity } from "@/lib/study-reflection-api";
import { confirmStudyPlan, getStudyPlan, studyPlanCalendarUrl, type PlanItem, type StudyPlan } from "@/lib/study-plan-api";
import { getStudyAgenda, type StudyAgendaTask } from "@/lib/today-api";
import { updateTaskCard, type TaskCard, type TaskCardChanges } from "@/lib/task-board-api";
import { refreshTaskBoard, useTaskBoard } from "@/lib/task-board-store";
import { StudioCard, StudioHero, StudioSectionHeading } from "./StudioUI";
import { secondaryClass, useAccountEpoch, useStudioCourses } from "./shared";
import { useSpaceCopy } from "./space-copy";
import { StudyWorkflowLinks } from "./StudyWorkflowLinks";
import {
  calendarDayForDeadline,
  calendarDays,
  calendarOpenTasks,
  calendarReminders,
  dateForCalendarDay,
  draftDateBounds,
  draftKey,
  isCalendarDay,
  moveTaskDeadline,
  stepCalendarDay,
  stepCalendarMonth,
  type CalendarReminder,
} from "./study-calendar";

const PROPOSAL_LIMIT = 3;
const weekOffsets = Array.from({ length: 7 }, (_, index) => index);
const arrowOffset: Record<string, number | undefined> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
const planAction = "inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-[var(--studio-accent)] px-3 py-2 text-sm font-semibold text-[var(--studio-surface)] hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--studio-accent)] disabled:opacity-50";

export default function StudyCalendar() {
  const params = useSearchParams();
  const workspace = studioWorkspace(params);
  const today = useLocalCalendarDay();
  const { copy } = useSpaceCopy();
  const epoch = useAccountEpoch();
  const initialCourse = params.get("course") ?? "";
  const agendaView = params.get("agenda") === "today" ? "today" : params.get("agenda") === "week" ? "week" : null;
  if (!today) return <p role="status" className="p-5 text-sm">{copy("读取日历…", "Loading calendar…")}</p>;
  return <ScopedCalendar today={today} key={JSON.stringify([workspace, epoch, initialCourse])} workspace={workspace} initialCourse={initialCourse} agendaView={agendaView} />;
}

function DueTaskList({ workspace, view }: { workspace: string; view: "today" | "week" }) {
  const { copy } = useSpaceCopy();
  const [tasks, setTasks] = useState<StudyAgendaTask[] | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const { board } = useTaskBoard();
  useEffect(() => {
    const controller = new AbortController();
    void getStudyAgenda(workspace, controller.signal).then(agenda => {
      if (controller.signal.aborted) return;
      setError(agenda.tasks === null);
      setTasks(agenda.tasks?.filter(task => task.overdue || (view === "today" ? task.due_today : task.this_week)) ?? null);
    }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [attempt, board?.revision, view, workspace]);
  return (
    <StudioCard className="space-y-2">
      <StudioSectionHeading title={view === "today" ? copy("今天到期和已逾期", "Due today and overdue") : copy("本周安排和已逾期", "This week and overdue")} />
      {error ? <p role="alert">{copy("任务读取失败。", "Could not load tasks.")}{" "}<button type="button" className="underline" onClick={() => setAttempt(value => value + 1)}>{copy("重试", "Retry")}</button></p>
        : tasks === null ? <p role="status">{copy("读取任务…", "Loading tasks…")}</p>
        : tasks.length === 0 ? <p>{copy("目前没有到期任务。", "No tasks due.")}</p>
        : <ul className="divide-y divide-[var(--studio-border)]">{tasks.map(task =>
          <li key={task.id} className="flex flex-wrap items-baseline gap-x-2 py-2 text-sm">
            <span className="text-[var(--studio-muted)]">{task.course_name || copy("未归课", "Unassigned")}</span>
            <Link className="font-medium underline underline-offset-2" href={studioHref("/tasks/" + encodeURIComponent(task.id), workspace)}>{task.title}</Link>
            <span className="text-[var(--studio-muted)]">{task.overdue ? copy("逾期", "Overdue") : copy("截止", "Due")} · {task.due}</span>
          </li>
        )}</ul>}
    </StudioCard>
  );
}

interface CalendarEntry {
  reminders: CalendarReminder[];
  tasks: TaskCard[];
  drafts: PlanItem[];
}

function buildCalendarEntries(
  reminders: CalendarReminder[],
  tasks: TaskCard[],
  drafts: PlanItem[],
  overrides: Record<string, string>,
) {
  const index = new Map<string, CalendarEntry>();
  const get = (day: string) => {
    if (!index.has(day)) index.set(day, { reminders: [], tasks: [], drafts: [] });
    return index.get(day)!;
  };
  for (const reminder of reminders) if (isCalendarDay(reminder.date)) get(reminder.date).reminders.push(reminder);
  for (const task of tasks) if (task.due_at) get(calendarDayForDeadline(task.due_at)).tasks.push(task);
  for (const draft of drafts) get(overrides[draftKey(draft)] ?? draft.due).drafts.push(draft);
  return index;
}

function taskStudyHref(task: TaskCard, workspace: string) {
  if (!task.course_id) return studioHref("/tasks/" + encodeURIComponent(task.id), workspace);
  const query = new URLSearchParams({ course: task.course_id, task: task.id });
  return studioHref("/studio/study?" + query.toString(), workspace);
}

function ScopedCalendar({ today, workspace, initialCourse, agendaView }: { today: string; workspace: string; initialCourse: string; agendaView: "today" | "week" | null }) {
  const { copy, language } = useSpaceCopy();
  const [selected, setSelected] = useState(today);
  const month = selected.slice(0, 7);
  const { first, last, leading, days } = calendarDays(month);
  const formattedMonth = new Intl.DateTimeFormat(language, { month: "long", year: "numeric" }).format(dateForCalendarDay(first));
  const fullDate = new Intl.DateTimeFormat(language, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  const shortDate = new Intl.DateTimeFormat(language, { month: "short", day: "numeric" });
  const confirmationDate = new Intl.DateTimeFormat(language, { month: "long", day: "numeric", year: "numeric" });
  const weekday = new Intl.DateTimeFormat(language, { weekday: "short" });
  const dayRefs = useRef(new Map<string, HTMLButtonElement>());
  const keyboardDay = useRef("");
  const dragged = useRef<string | null>(null);

  const { courses, loading: coursesLoading, error: coursesError, retry: retryCourses } = useStudioCourses(workspace);
  const { board, error: boardError } = useTaskBoard();
  const activeCourses = courses.filter(course => course.status !== "archived");
  const reminders = calendarReminders(activeCourses);
  const tasks = calendarOpenTasks(board?.cards ?? [], workspace);
  const monthReminders = reminders.filter(reminder => reminder.date.startsWith(month));
  const examCount = monthReminders.filter(reminder => reminder.kind === "exam").length;
  const dueTasks = tasks.filter(task => calendarDayForDeadline(task.due_at!).startsWith(month));
  const nextTask = tasks.find(task => calendarDayForDeadline(task.due_at!) >= today) ?? tasks[0];

  const [activityAttempt, setActivityAttempt] = useState(0);
  const activityKey = month + "/" + activityAttempt;
  const [activityResult, setActivityResult] = useState<{ key: string; days?: string[] } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    getStudyActivity(first, last, controller.signal, workspace)
      .then(result => {
        if (!controller.signal.aborted) setActivityResult({ key: activityKey, days: result.activity_dates });
      })
      .catch(() => {
        if (!controller.signal.aborted) setActivityResult({ key: activityKey });
      });
    return () => controller.abort();
  }, [activityKey, first, last, workspace]);
  const activity = activityResult?.key === activityKey ? activityResult : null;
  const stamps = new Set(activity?.days ?? []);
  const monthDetails = [
    activity?.days
      ? copy(`本月学习 ${stamps.size} 天`, `${stamps.size} study ${stamps.size === 1 ? "day" : "days"} this month`)
      : activity ? "" : copy("正在核对本月学习记录", "Checking this month’s study activity"),
    board ? copy(`${dueTasks.length} 项待完成`, `${dueTasks.length} open scheduled ${dueTasks.length === 1 ? "task" : "tasks"}`) : "",
    !coursesLoading && !coursesError
      ? copy(`${examCount} 条考纲考试日期`, `${examCount} syllabus exam ${examCount === 1 ? "date" : "dates"}`)
      : "",
  ].filter(Boolean).join(" · ");

  const [courseChoice, setCourseChoice] = useState(initialCourse);
  const course = activeCourses.find(item => item.id === courseChoice) ?? activeCourses[0];
  const courseId = course?.id ?? "";
  const [planAttempt, setPlanAttempt] = useState(0);
  const planKey = courseId + "/" + planAttempt;
  const [planResult, setPlanResult] = useState<{ key: string; plan?: StudyPlan } | null>(null);
  useEffect(() => {
    if (!courseId) return;
    const controller = new AbortController();
    getStudyPlan(courseId, undefined, workspace, controller.signal)
      .then(plan => {
        if (!controller.signal.aborted) setPlanResult({ key: planKey, plan });
      })
      .catch(() => {
        if (!controller.signal.aborted) setPlanResult({ key: planKey });
      });
    return () => controller.abort();
  }, [courseId, planKey, workspace]);
  const current = planResult?.key === planKey ? planResult : null;
  const plan = current?.plan;
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; failed?: boolean } | null>(null);
  const drafts = plan && planKey !== saved ? plan.items.slice(0, PROPOSAL_LIMIT) : [];
  const bounds = plan ? draftDateBounds(plan, today) : { min: today, max: undefined };
  const byDate = buildCalendarEntries(reminders, tasks, drafts, overrides);
  const selectedEntries = byDate.get(selected);
  const [undo, setUndo] = useState<{ id: string; changes: TaskCardChanges & { expected_updated_at: string } } | null>(null);
  const [undoBusy, setUndoBusy] = useState(false);
  const [taskMessage, setTaskMessage] = useState("");

  useEffect(() => {
    if (keyboardDay.current !== selected) return;
    dayRefs.current.get(selected)?.focus();
    keyboardDay.current = "";
  }, [selected]);

  function changeMonth(shift: number) {
    setSelected(stepCalendarMonth(month, shift) + "-01");
  }

  function moveKeyboard(event: KeyboardEvent<HTMLButtonElement>, day: string) {
    const shift = arrowOffset[event.key];
    if (shift === undefined) return;
    event.preventDefault();
    const target = stepCalendarDay(day, shift);
    keyboardDay.current = target;
    setSelected(target);
  }

  function placeDraft(key: string, day: string) {
    if (saving || !drafts.some(item => draftKey(item) === key)) return;
    if (!isCalendarDay(day) || day < bounds.min || (bounds.max && day > bounds.max)) {
      setMessage({ text: copy("请选择今天起至考前的可安排日期。", "Choose an available date from today through the last day before the exam."), failed: true });
      return;
    }
    setMessage(null);
    setOverrides(previous => ({ ...previous, [key]: day }));
    setSelected(day);
  }

  function dropDraft(event: DragEvent<HTMLButtonElement>, day: string) {
    const key = dragged.current;
    if (!key) return;
    event.preventDefault();
    dragged.current = null;
    placeDraft(key, day);
  }

  function chooseCourse(id: string) {
    setCourseChoice(id);
    setSaved("");
    setOverrides({});
    setMessage(null);
  }

  async function savePlan() {
    if (!plan || saving || !drafts.length) return;
    const epoch = recoveryPrincipalEpoch();
    setSaving(true);
    setMessage(null);
    try {
      const result = await confirmStudyPlan(courseId, {
        expected_plan_version: plan.plan_version,
        limit: PROPOSAL_LIMIT,
        workspace_id: workspace,
        tz: plan.timezone,
        due_overrides: drafts.flatMap(item => {
          const due = overrides[draftKey(item)];
          return due && due !== item.due ? [{ material_id: item.material_id, point_id: item.point_id, due }] : [];
        }),
      });
      if (epoch !== recoveryPrincipalEpoch()) return;
      setSaved(planKey);
      const count = result.created_card_ids.length;
      const updatedCount = result.updated_card_ids?.length ?? 0;
      const unchanged = Math.max(0, result.existing_card_ids.length - updatedCount);
      const affected = new Set([...result.created_card_ids, ...(result.updated_card_ids ?? [])]);
      if (!affected.size) result.existing_card_ids.forEach(id => affected.add(id));
      const earliest = (result.board?.cards ?? [])
        .filter(card => affected.has(card.id) && card.due_at)
        .map(card => calendarDayForDeadline(card.due_at!))
        .filter(day => day.length > 0)
        .sort()[0];
      if (earliest) setSelected(earliest);
      const parts: string[] = [];
      if (count) parts.push(copy(`已添加 ${count} 项`, `Added ${count}`));
      if (updatedCount) parts.push(copy(`已改期 ${updatedCount} 项`, `Rescheduled ${updatedCount}`));
      if (unchanged) parts.push(copy(`保留 ${unchanged} 项已有安排`, `Kept ${unchanged} previously scheduled tasks`));
      const actions = parts.length ? parts.join(copy("，", ", ")) : copy("没有新增或改期", "No new or rescheduled tasks");
      setMessage({ text: earliest
        ? copy(
          `${actions}，最早在 ${confirmationDate.format(dateForCalendarDay(earliest))}。`,
          `${actions}; earliest on ${confirmationDate.format(dateForCalendarDay(earliest))}.`,
        )
        : copy(`${actions}。`, `${actions}.`) });
    } catch (error) {
      if (epoch !== recoveryPrincipalEpoch()) return;
      if ((error as { status?: number }).status === 409) {
        setOverrides({});
        setPlanAttempt(value => value + 1);
        setMessage({ text: copy("原计划有变化，请查看更新后的提案再确认。", "The plan changed. Review the refreshed proposal before confirming."), failed: true });
      } else {
        setMessage({ text: copy("安排未保存。请核对日期后重试。", "The schedule could not be saved. Check the dates and try again."), failed: true });
      }
    } finally {
      if (epoch === recoveryPrincipalEpoch()) setSaving(false);
    }
  }

  async function undoTask() {
    if (!undo || undoBusy) return;
    setUndoBusy(true);
    setTaskMessage("");
    try {
      await updateTaskCard(undo.id, undo.changes);
      setUndo(null);
      setTaskMessage(copy("已撤销。", "Change undone."));
    } catch {
      setUndo(null);
      void refreshTaskBoard();
      setTaskMessage(copy("任务已变化，未能撤销。", "This task changed and could not be undone."));
    } finally {
      setUndoBusy(false);
    }
  }

  return <main className="h-full min-h-0 overflow-y-auto">
    <div className="studio-page space-y-5">
      <StudyWorkflowLinks active="plan" workspace={workspace} />
      {agendaView && <DueTaskList workspace={workspace} view={agendaView} />}
      <StudioHero title={formattedMonth} description={monthDetails} actions={<div className="flex gap-1">
        <button type="button" className={secondaryClass} aria-label={copy("上个月", "Previous month")} onClick={() => changeMonth(-1)}><ChevronLeft size={16} aria-hidden /></button>
        <button type="button" className={secondaryClass} onClick={() => setSelected(today)}>{copy("今天", "Today")}</button>
        <button type="button" className={secondaryClass} aria-label={copy("下个月", "Next month")} onClick={() => changeMonth(1)}><ChevronRight size={16} aria-hidden /></button>
      </div>} />

      {activity && !activity.days && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">
        {copy("本月学习记录暂时不可用。", "This month’s study activity is unavailable.")}
        <button type="button" className={secondaryClass} onClick={() => setActivityAttempt(value => value + 1)}>{copy("重试", "Try again")}</button>
      </div>}
      {coursesError && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">{copy("未能读取学习空间。", "Study spaces could not be loaded.")}
        <button type="button" className={secondaryClass} onClick={retryCourses}>{copy("重试", "Try again")}</button>
      </div>}
      {boardError && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">{copy("任务未能刷新。", "Tasks could not be refreshed.")}
        <button type="button" className={secondaryClass} onClick={() => void refreshTaskBoard()}>{copy("重试", "Try again")}</button>
      </div>}

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(17rem,24rem)]">
        <StudioCard className="space-y-4">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-[var(--studio-muted)]">
            <span className="inline-flex items-center gap-1.5"><Stamp size={14} aria-hidden />{copy("已记录学习", "Study recorded")}</span>
            <span>{copy("考试或截止日期", "Exam or deadline")}</span>
            <span className="rounded border border-[var(--studio-border)] px-1.5 py-0.5">{copy("任务", "Tasks")}</span>
            {drafts.length > 0 && <span className="rounded border border-dashed border-[var(--studio-accent)] px-1.5 py-0.5">{copy("待确认安排", "Unconfirmed")}</span>}
          </div>
          <div className="studio-calendar-grid">
            {weekOffsets.map(offset => <span key={offset} className="py-1 text-center text-xs font-semibold text-[var(--studio-muted)]">
              {weekday.format(dateForCalendarDay(stepCalendarDay("2024-01-01", offset)))}
            </span>)}
            {Array.from({ length: leading }, (_, index) => <div key={"blank-" + index} aria-hidden />)}
            {days.map(day => {
              const entry = byDate.get(day);
              const hasStamp = stamps.has(day);
              const remindersCount = entry?.reminders.length ?? 0;
              const tasksCount = entry?.tasks.length ?? 0;
              const draftCount = entry?.drafts.length ?? 0;
              const label = [fullDate.format(dateForCalendarDay(day)), hasStamp ? copy("已记录学习", "study recorded") : "",
                remindersCount ? copy(`${remindersCount} 项考试或截止日期`, `${remindersCount} ${remindersCount === 1 ? "exam or deadline" : "exams or deadlines"}`) : "",
                tasksCount ? copy(`${tasksCount} 项任务`, `${tasksCount} ${tasksCount === 1 ? "task" : "tasks"}`) : "",
                draftCount ? copy(`${draftCount} 项待确认`, `${draftCount} unconfirmed`) : ""].filter(Boolean).join(", ");
              return <button key={day} type="button" aria-label={label} aria-pressed={day === selected}
                aria-current={day === today ? "date" : undefined} tabIndex={day === selected ? 0 : -1}
                ref={node => { if (node) dayRefs.current.set(day, node); else dayRefs.current.delete(day); }}
                className="studio-calendar-day"
                onClick={() => setSelected(day)} onKeyDown={event => moveKeyboard(event, day)}
                onDragOver={event => { if (dragged.current) event.preventDefault(); }}
                onDrop={event => dropDraft(event, day)}>
                <span className="studio-calendar-number">{Number(day.slice(-2))}</span>
                {hasStamp && <Stamp className="studio-calendar-stamp" size={15} aria-hidden />}
                {remindersCount > 0 && <span className="studio-calendar-reminder">{entry?.reminders.some(item => item.kind === "exam") ? copy("考", "Exam") : copy("截止", "Due")}</span>}
                {tasksCount > 0 && <span className="studio-calendar-task">{tasksCount}</span>}
                {draftCount > 0 && <span className="studio-calendar-draft">{draftCount}</span>}
              </button>;
            })}
          </div>
          {monthReminders.some(item => !isCalendarDay(item.date)) && <ul className="space-y-2 text-sm text-[var(--studio-muted)]">
            {monthReminders.filter(item => !isCalendarDay(item.date)).map(item => <li key={item.key}>
              {item.title} · {item.subtitle} · {copy("考试日期待定", "Exact exam date pending")}
            </li>)}
          </ul>}
        </StudioCard>

        <div className="space-y-4">
          <StudioCard className="space-y-3">
            <StudioSectionHeading title={copy("下一项", "Up next")} actions={
              <Link href={studioHref(`/tasks${courseId ? `?course=${encodeURIComponent(courseId)}` : ""}`, workspace)}
                className={secondaryClass}>{copy("新建任务", "New task")}</Link>
            } />
            {nextTask ? <div className="space-y-2">
              <p className="text-sm font-semibold">{nextTask.title}</p>
              <p className="text-xs text-[var(--studio-muted)]">{shortDate.format(dateForCalendarDay(calendarDayForDeadline(nextTask.due_at!)))}</p>
              <Link className={planAction} href={taskStudyHref(nextTask, workspace)}>
                {copy("开始学习", "Start studying")} <ArrowUpRight size={15} aria-hidden />
              </Link>
            </div> : <p className="text-sm text-[var(--studio-muted)]">
              {board ? copy("还没有待完成的安排。", "There are no open scheduled tasks.") : copy("正在读取任务…", "Loading tasks…")}
            </p>}
          </StudioCard>

          <StudioCard className="space-y-3">
            <StudioSectionHeading title={copy("待安排", "Plan proposal")} />
            {activeCourses.length > 0 ? <label className="block text-sm">
              {copy("学习空间", "Study space")}
              <select className="mt-1 block min-h-10 w-full rounded-lg border border-[var(--studio-border)] bg-[var(--studio-surface)] px-2"
                value={courseId} disabled={saving} onChange={event => chooseCourse(event.target.value)}>
                {activeCourses.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label> : !coursesLoading && !coursesError ? (
              <Link className={secondaryClass} href={studioHref("/courses", workspace)}>{copy("打开学习空间", "Open study spaces")}</Link>
            ) : null}
            {courseId && !current && <p role="status" className="text-sm text-[var(--studio-muted)]">{copy("正在读取建议安排…", "Loading a plan proposal…")}</p>}
            {current && !plan && <button type="button" className={secondaryClass} onClick={() => setPlanAttempt(value => value + 1)}>{copy("未能读取安排，重试", "Retry loading the proposal")}</button>}
            {plan?.items.length === 0 && <p className="text-sm text-[var(--studio-muted)]">{copy("没有可安排的课内知识点。导入资料后可生成提案。", "No course points are ready to schedule. Import material to build a proposal.")}</p>}
            {drafts.length > 0 && <>
              <p className="text-xs leading-5 text-[var(--studio-muted)]">{copy("拖到日历或直接选日期，确认后才写入。", "Drag to the calendar or choose a date. Confirm to save it.")}</p>
              <ul className="space-y-2">
                {drafts.map(item => {
                  const key = draftKey(item);
                  return <li key={key} draggable={!saving} onDragStart={event => {
                    dragged.current = key;
                    event.dataTransfer.setData("text/plain", key);
                    event.dataTransfer.effectAllowed = "move";
                  }} onDragEnd={() => { dragged.current = null; }}
                    className="cursor-grab space-y-2 rounded-lg border border-dashed border-[var(--studio-accent)]/60 p-2.5 active:cursor-grabbing">
                    <div className="flex justify-between gap-2 text-sm"><span>{item.title}</span><span className="shrink-0 text-[var(--studio-muted)]">{item.minutes}′</span></div>
                    <input type="date" min={bounds.min} max={bounds.max} disabled={saving}
                      aria-label={copy(`${item.title}的建议日期`, `Proposed date for ${item.title}`)}
                      value={overrides[key] ?? item.due}
                      onChange={event => { if (event.target.value) placeDraft(key, event.target.value); }}
                      className="min-h-10 max-w-full rounded-md border border-[var(--studio-border)] bg-[var(--studio-surface)] px-2 text-sm" />
                  </li>;
                })}
              </ul>
              <button type="button" className={planAction} onClick={() => void savePlan()} disabled={saving} aria-busy={saving}>
                {saving ? copy("正在确认…", "Confirming…") : copy("确认安排", "Confirm schedule")}
              </button>
            </>}
            {courseId && tasks.some(task => task.course_id === courseId) && (
              <a className={secondaryClass} href={studyPlanCalendarUrl(courseId, workspace)} download="study-plan.ics">
                {copy("导出 .ics", "Export .ics")}
              </a>
            )}
            {message && <p role={message.failed ? "alert" : "status"} className="text-sm">{message.text}</p>}
          </StudioCard>
        </div>
      </div>

      <StudioCard className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <StudioSectionHeading title={fullDate.format(dateForCalendarDay(selected))} />
          <Link className={secondaryClass} href={studioHref('/tasks?date=' + selected, workspace)}>{copy('添加安排', 'Add to calendar')}</Link>
        </div>
        {selectedEntries?.reminders.map(item => <div key={item.key} className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--studio-border)] pb-2 text-sm">
          <span>{item.title}{item.subtitle ? " · " + item.subtitle : ""} · {item.kind === "exam" ? copy("考试", "Exam") : copy("目标截止", "Goal deadline")}</span>
          <Link className={secondaryClass} href={studioHref("/courses/" + encodeURIComponent(item.courseId), workspace)}>{copy("打开学习空间", "Open study space")}</Link>
        </div>)}
        {selectedEntries?.tasks.map(task => <ScheduledTask key={task.id + "/" + task.updated_at} task={task} today={today} workspace={workspace}
          onChange={(action, nextUndo) => {
            setTaskMessage(action === "skip" ? copy("已跳过。", "Task skipped.") : copy("已保存新日期。", "New date saved."));
            setUndo(nextUndo);
          }} />)}
        {selectedEntries?.drafts.map(item => <p key={draftKey(item)} className="rounded-lg border border-dashed border-[var(--studio-accent)]/60 p-2.5 text-sm">
          {item.title} · {copy("待确认", "Unconfirmed")}
        </p>)}
        {!selectedEntries && <p className="text-sm text-[var(--studio-muted)]">{copy("这天没有计划事项。", "There are no scheduled items on this day.")}</p>}
        {taskMessage && <p className="text-sm" role="status">{taskMessage}</p>}
        {undo && <button type="button" className={secondaryClass} disabled={undoBusy} onClick={() => void undoTask()}>{copy("撤销刚才的改动", "Undo last change")}</button>}
      </StudioCard>
    </div>
  </main>;
}

function ScheduledTask({ task, today, workspace, onChange }: {
  task: TaskCard;
  today: string;
  workspace: string;
  onChange: (action: "date" | "skip", undo: { id: string; changes: TaskCardChanges & { expected_updated_at: string } } | null) => void;
}) {
  const { copy } = useSpaceCopy();
  const [action, setAction] = useState<"date" | "skip" | null>(null);
  const [date, setDate] = useState(calendarDayForDeadline(task.due_at!));
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function confirm() {
    if (!action || busy || (action === "date" && (!isCalendarDay(date) || date < today))) return;
    const epoch = recoveryPrincipalEpoch();
    setBusy(true);
    setFailed(false);
    try {
      const changes = action === "date" ? { due_at: moveTaskDeadline(task.due_at!, date) } : { skipped: true };
      const result = await updateTaskCard(task.id, { ...changes, expected_updated_at: task.updated_at });
      if (recoveryPrincipalEpoch() !== epoch) return;
      const updated = result.cards.find(card => card.id === task.id);
      onChange(action, updated ? {
        id: task.id, changes: { due_at: task.due_at, skipped: task.skipped ?? false, expected_updated_at: updated.updated_at },
      } : null);
      setAction(null);
    } catch {
      if (recoveryPrincipalEpoch() !== epoch) return;
      setFailed(true);
      void refreshTaskBoard();
    } finally {
      if (recoveryPrincipalEpoch() === epoch) setBusy(false);
    }
  }

  return <div className="space-y-2 border-b border-[var(--studio-border)] pb-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="text-sm font-semibold">{task.title}</span>
      <div className="flex flex-wrap gap-2">
        <Link className={secondaryClass} href={taskStudyHref(task, workspace)}>{copy("开始", "Start")}</Link>
        <button type="button" className={secondaryClass} disabled={busy} onClick={() => setAction("date")}>{copy("改期", "Change date")}</button>
        <button type="button" className={secondaryClass} disabled={busy} onClick={() => setAction("skip")}>{copy("跳过", "Skip")}</button>
      </div>
    </div>
    {action && <div className="flex flex-wrap items-center gap-2 text-sm">
      {action === "date" ? <input type="date" min={today} value={date} disabled={busy}
        aria-label={copy("新的任务日期", "New task date")} onChange={event => setDate(event.target.value)}
        className="min-h-10 rounded-md border border-[var(--studio-border)] bg-[var(--studio-surface)] px-2" />
        : <span>{copy("确认跳过这个任务？", "Skip this task?")}</span>}
      <button type="button" className={planAction} disabled={busy || (action === "date" && (!isCalendarDay(date) || date < today))} onClick={() => void confirm()}>
        {copy("确认", "Confirm")}
      </button>
      <button type="button" className={secondaryClass} disabled={busy} onClick={() => setAction(null)}>{copy("取消", "Cancel")}</button>
    </div>}
    {failed && <p className="text-sm" role="alert">{copy("改动未保存。请查看任务最新状态。", "The change could not be saved. Check the latest task state.")}</p>}
  </div>;
}

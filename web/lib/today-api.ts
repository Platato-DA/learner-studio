import { apiFetch, apiUrl } from "@/lib/api";
import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";

export interface TodayExam {
  unit_id: string;
  title: string;
  date: string;
  days: number;
  weight: number | null;
}

export interface TodayMaterialState {
  total: number;
  readable: number;
  processing: number;
  unreadable: number;
}

export interface TodayCourse {
  course_id: string;
  name: string;
  color: string;
  status: string;
  points: { total: number; confirmed: number; to_review: number } | null;
  materials: number;
  /** Whole upload set — readable files are a subset of this, never the whole story. */
  material_state?: TodayMaterialState;
  exam: TodayExam | null;
  open_tasks: number;
  due: Array<{
    task_id?: string;
    title: string;
    due_at: string;
    overdue: boolean;
    /** The card's version, so a one-tap change can name what it edited. */
    updated_at?: string;
  }>;
  due_today: string[];
}

export interface TodayAgenda {
  today: string;
  timezone: string;
  courses: TodayCourse[];
  totals: {
    courses: number;
    open_tasks: number;
    due_today: number;
    to_review: number;
    exams_this_week: number;
  };
  window?: { starts: string; ends: string };
}

export interface StudyAgendaTask {
  id: string;
  title: string;
  course_id: string;
  course_name: string;
  due: string | null;
  overdue: boolean;
  due_today: boolean;
  this_week: boolean;
  next_action: string;
  status: string;
  updated_at: string;
}

export interface StudyAgendaSnapshot {
  workspace_id: string;
  today: string;
  week_ends: string;
  tasks: StudyAgendaTask[] | null;
}

export async function getStudyAgenda(workspace: string, signal?: AbortSignal): Promise<StudyAgendaSnapshot> {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const res = await apiFetch(apiUrl(scopedUrl(`/api/learner/agenda?tz=${encodeURIComponent(tz)}`, workspace)), { signal });
  if (!res.ok) throw new Error("Failed to load study agenda");
  return res.json();
}

/** The account's own day: courses, deadlines and review gaps. */
export async function getTodayAgenda(): Promise<TodayAgenda> {
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const query = new URLSearchParams({ tz: timezone });
  const workspace = activeWorkspaceId();
  if (workspace) query.set("dt_workspace", workspace);
  const res = await apiFetch(apiUrl(`/api/learner/today?${query}`));
  if (!res.ok) throw new Error("Failed to load today");
  return (await res.json()) as TodayAgenda;
}

/** Course pages stay the place where a course is opened, so links share one shape. */
export function courseHref(courseId: string): string {
  const path = `/courses/${encodeURIComponent(courseId)}`;
  const workspace = activeWorkspaceId();
  return workspace ? scopedUrl(path, workspace) : path;
}

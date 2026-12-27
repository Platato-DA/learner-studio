// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { pageActionClass } from '@/components/layout/FeaturePage'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { fetchAuthStatus } from "@/lib/auth";
import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";
import { useParams, useRouter } from "next/navigation";
import {
  Archive,
  ArrowLeft,
  BookOpen,
  CircleAlert,
  MessageSquare,
  MessageSquarePlus,
  MoreHorizontal,
  Pencil,
  Trash2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { CourseStudyPlan } from "@/features/learner-studio/CourseStudyPlan";
import { CourseTasks } from "@/features/learner-studio/CourseTasks";
import { CourseChatRail } from "@/features/learner-studio/CourseChatRail";
import { courseScope, studioConversationHref } from "@/lib/studio-conversation";
import { courseReturnHref } from "@/lib/workbench-routes";
import { CourseMaterials, type CourseMaterialAction, type CourseMaterialsReadiness } from "@/features/learner-studio/CourseMaterials";
import { listCourseMaterials } from "@/lib/course-materials-api";
import { listSampleSpaces } from "@/lib/sample-spaces-api";
import { ProbabilityPilot } from "@/features/learner-studio/ProbabilityPilot";
import { useStudioCopy } from "@/features/learner-studio/copy";
import { StudioCard, StudioEvidenceBadge, StudioHero, StudioPill } from "@/features/learner-studio/StudioUI";
import { GoalRoadmap } from "@/features/learner-studio/GoalRoadmap";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";
import CourseConventions from "@/components/courses/CourseConventions";
import CourseDialog from "@/components/courses/CourseDialog";
import CourseProgress from "@/components/courses/CourseProgress";
import CourseResources from "@/components/courses/CourseResources";
import CourseSyllabus from "@/components/courses/CourseSyllabus";
import OrganizedSessionList from "@/components/courses/OrganizedSessionList";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { isApiError } from "@/shared/api/errors";
import Tooltip from "@/shared/ui/Tooltip";
import {
  RECOVERY_PRINCIPAL_CHANGED,
  recoveryPrincipalEpoch,
} from "@/lib/recovery-principal";
import {
  attachCourseResource,
  deleteCourse,
  detachCourseResource,
  getCourseState,
  listCourses,
  setCourseSyllabus,
  setSyllabusUnitCovered,
  updateCourse,
  type CourseResourceKind,
  type CourseState,
  type StudyCourse,
} from "@/lib/courses-api";
import {
  deleteSession,
  listAllSessions,
  updateSessionOrganization,
  updateSessionTitle,
  type SessionOrganizationPatch,
  type SessionSummary,
} from "@/lib/session-api";

const CourseReviewPack = dynamic(() => import("@/features/learner-studio/CourseReviewPack").then(m => m.CourseReviewPack));
const panels = ["materials", "points", "roadmap", "tasks", "notes", "chat"] as const;
type SpacePanel = (typeof panels)[number];

function subscribeRoute(listener: () => void) {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
}

function CourseResume({ courseId, workspace, search, manual, available, reload }: {
  courseId: string; workspace: string; search: string; manual: boolean; available: boolean; reload: () => void;
}) {
  const { copy } = useSpaceCopy();
  const { replace } = useRouter();
  const [attempt, setAttempt] = useState(manual ? 0 : 1);
  const [failure, setFailure] = useState<"draft" | "conversation">();
  const request = useRef<AbortController | null>(null);
  useEffect(() => {
    if (!attempt || !available) return;
    const controller = new AbortController();
    request.current = controller;
    async function resume() {
      const { DraftFlushError, resolveCourseConversation } = await import("@/lib/course-resume");
      try {
        const { href } = await resolveCourseConversation(courseId, workspace, new URLSearchParams(search), controller.signal);
        if (!controller.signal.aborted) replace(href);
      } catch (error) {
        if (!controller.signal.aborted) setFailure(error instanceof DraftFlushError ? "draft" : "conversation");
      }
    }
    void resume().catch(() => { if (!controller.signal.aborted) setFailure("conversation"); });
    return () => controller.abort();
  }, [attempt, available, courseId, replace, search, workspace]);

  const stopped = failure || !available;
  return <div className="flex flex-wrap items-center gap-2 py-3 text-sm">
    {stopped ? <span role="alert">{failure === "draft"
      ? copy("草稿未保存，请检查存储空间后重试。", "Draft not saved. Check your storage and try again.")
      : copy("未能打开指定对话。请重试或留在课程。", "Could not open this conversation. Try again or stay in the course.")}</span>
      : attempt > 0 && <span role="status">{copy("正在打开指定对话…", "Opening conversation…")}</span>}
    {(stopped || !attempt) && <button type="button" className={pageActionClass()} onClick={() => {
      if (!available) return reload();
      setFailure(undefined);
      setAttempt(value => value + 1);
    }}>{stopped ? copy("重试", "Try again") : copy("打开指定对话", "Open conversation")}</button>}
    <button type="button" className={pageActionClass("secondary")} onClick={() => {
      request.current?.abort();
      replace(courseReturnHref(courseId, workspace, new URLSearchParams(search), window.location.hash), { scroll: false });
    }}>{copy("留在课程", "Stay in course")}</button>
  </div>;
}

export default function CourseDetailPage() {
  const { courseId } = useParams<{ courseId: string }>();
  const identityEpoch = useSyncExternalStore(subscribeIdentity, recoveryPrincipalEpoch, () => 0);
  const workspace = activeWorkspaceId();
  // Discard every panel, portal and draft together, before the new owner's first paint.
  return <main><CourseDetail key={JSON.stringify([identityEpoch, workspace, courseId])}
    courseId={courseId} workspace={workspace} identityEpoch={identityEpoch} /></main>;
}

function CourseDetail({ courseId, workspace, identityEpoch }: {
  courseId: string; workspace: string; identityEpoch: number;
}) {
  const { t } = useTranslation();
  const { copy } = useStudioCopy();
  const { copy: ux } = useSpaceCopy();
  const router = useRouter();
  const search = useSyncExternalStore(subscribeRoute, () => window.location.search, () => "");
  const query = new URLSearchParams(search);
  const resuming = query.has("conversation");
  const materialLink = query.has("material") || query.has("page");
  const openCourseConversation = (sessionId: string) => {
    const query = new URLSearchParams({ scope: `course:${courseId}` });
    router.push(scopedUrl(`/chat/${encodeURIComponent(sessionId)}?${query}`));
  };
  const [course, setCourse] = useState<StudyCourse | null>(null);
  const [courses, setCourses] = useState<StudyCourse[]>([]);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [state, setState] = useState<CourseState | null>(null);
  const [loading, setLoading] = useState(true);
  // Session and shelf failures remain independent of course access.
  const [loadError, setLoadError] = useState(false);
  const [missing, setMissing] = useState(false);
  const [sessionsError, setSessionsError] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [materialsCount, setMaterialsCount] = useState<number | null>();
  const [probabilitySampleId, setProbabilitySampleId] = useState<string | null>(null);
  const [deleteMaterials, setDeleteMaterials] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [chosenPanel, setChosenPanel] = useState<SpacePanel | null>(null);
  const [materialAction, setMaterialAction] = useState<CourseMaterialAction | null>(null);
  const [materialsReadiness, setMaterialsReadiness] =
    useState<CourseMaterialsReadiness | null>(null);

  const requestRef = useRef<symbol | null>(null);

  useEffect(() => {
    const fromHash = () => {
      const hash = window.location.hash.slice(1);
      setChosenPanel(panels.find((panel) => panel === hash) ?? null);
    };
    fromHash();
    setMaterialAction(null);
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, [courseId]);

  function showPanel(panel: SpacePanel) {
    setChosenPanel(panel);
    window.history.replaceState(window.history.state, "", `#${panel}`);
  }

  const denyAccess = useCallback(() => {
    requestRef.current = null;
    setCourse(null);
    setCourses([]);
    setState(null);
    setSessions([]);
    setMaterialAction(null);
    setMaterialsReadiness(null);
    setEditOpen(false);
    setDeleteOpen(false);
    setMissing(true);
    setLoading(false);
  }, []);

  const load = useCallback(async () => {
    const requestId = Symbol();
    requestRef.current = requestId;
    const isCurrent = () => requestRef.current === requestId && activeWorkspaceId() === workspace &&
      recoveryPrincipalEpoch() === identityEpoch;

    setLoading(true);
    setLoadError(false);
    setMissing(false);

    // Supporting data starts immediately and fails into its own panel; the
    // course's aggregate decides whether this page exists at all.
    const coursesRequest = listCourses({ force: true })
      .then((nextCourses) => {
        if (!isCurrent()) return null;
        // Keep whichever course this page already resolved, so a slow list
        // response cannot drop the course the aggregate just confirmed.
        setCourses((previous) => {
          const known = previous.find((item) => item.id === courseId);
          return known && !nextCourses.some((item) => item.id === courseId)
            ? upsertCourse(nextCourses, known)
            : nextCourses;
        });
        return nextCourses;
      })
      .catch(() => {
        // The shelf list is only here for conversation labels; a failure there
        // is not a statement about this course.
        return null;
      });
    if (!resuming) void listAllSessions({ force: true })
      .then((nextSessions) => {
        if (!isCurrent()) return;
        setSessions(nextSessions);
        setSessionsError(false);
      })
      .catch(() => {
        if (!isCurrent()) return;
        setSessionsError(true);
      });

    try {
      const nextState = await getCourseState(courseId, { force: true });
      if (!isCurrent()) return;
      if (!nextState) {
        // Older runtimes can return an empty aggregate. A rejected read never takes this path.
        const listed = await coursesRequest;
        if (isCurrent()) setCourse(listed?.find(item => item.id === courseId) ?? null);
      } else if (nextState.course.id === courseId) {
        setState(nextState);
        setCourse(nextState.course);
        setCourses((previous) => upsertCourse(previous, nextState.course));
      } else denyAccess();
    } catch (error) {
      if (!isCurrent()) return;
      setState(null);
      if (accessDenied(error)) {
        denyAccess();
      } else {
        setLoadError(true);
      }
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [courseId, resuming, workspace, identityEpoch, denyAccess]);

  useEffect(() => {
    void load();
    return () => { requestRef.current = null; };
  }, [load]);

  // A cookie can change outside this tab. Even a navigation to the same
  // fragment can reuse the document, so verify access without dropping a live draft.
  useEffect(() => {
    if (!course || missing) return;
    let current = true;
    const recheck = () => {
      void fetchAuthStatus();
      const request = requestRef.current;
      void getCourseState(courseId, { force: true }).catch(error => {
        if (current && request === requestRef.current && accessDenied(error)) denyAccess();
      });
    };
    const navigate = (event: Event) => {
      const next = event as Event & { hashChange?: boolean; destination?: { url: string } };
      if (next.hashChange || next.destination?.url === window.location.href) recheck();
    };
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    navigation?.addEventListener("navigate", navigate);
    window.addEventListener("focus", recheck);
    window.addEventListener("pageshow", recheck);
    window.addEventListener("popstate", recheck);
    return () => {
      current = false;
      navigation?.removeEventListener("navigate", navigate);
      window.removeEventListener("focus", recheck);
      window.removeEventListener("pageshow", recheck);
      window.removeEventListener("popstate", recheck);
    };
  }, [course, courseId, denyAccess, missing]);

  useEffect(() => {
    let current = true;
    setProbabilitySampleId(null);
    void listSampleSpaces(activeWorkspaceId() || undefined).then((samples) => {
      if (current) setProbabilitySampleId(samples.find((item) => item.key === "probability")?.course_id ?? null);
    }).catch(() => {
      // Unavailable registration cannot opt a course in.
    });
    return () => { current = false; };
  }, [courseId, identityEpoch]);

  // Recheck on every open and after uploads/removals. Ignore responses from
  // a closed dialog or a superseded list, including across account switches.
  const liveCount = materialsReadiness?.courseId === courseId ? materialsReadiness.materialCount : undefined;
  useEffect(() => {
    if (!deleteOpen) return;
    let current = true;
    setMaterialsCount(undefined);
    setDeleteMaterials(false);
    void listCourseMaterials(courseId).then(({ materials }) => {
      if (current) setMaterialsCount(materials.length);
    }).catch(error => {
      if (current && accessDenied(error)) return denyAccess();
      if (current) setMaterialsCount(null);
    });
    return () => { current = false; };
  }, [courseId, identityEpoch, deleteOpen, liveCount, denyAccess]);

  const courseSessions = useMemo(
    () =>
      sessions.filter((session) => session.preferences?.course_id === courseId),
    [courseId, sessions],
  );
  const activeSessions = useMemo(
    () => courseSessions.filter((session) => !session.preferences?.archived).sort((a, b) => b.updated_at - a.updated_at),
    [courseSessions],
  );
  const archivedSessions = useMemo(
    () => courseSessions.filter((session) => session.preferences?.archived),
    [courseSessions],
  );

  const patchSession = useCallback(
    async (sessionId: string, patch: SessionOrganizationPatch) => {
      await updateSessionOrganization(sessionId, patch);
      await load();
    },
    [load],
  );

  const renameSession = useCallback(
    async (sessionId: string, title: string) => {
      await updateSessionTitle(sessionId, title);
      await load();
    },
    [load],
  );

  const courseFailure = useCallback((error: unknown): never => {
    if (accessDenied(error)) denyAccess();
    throw error;
  }, [denyAccess]);

  const attachResource = useCallback(
    async (input: {
      kind: CourseResourceKind;
      ref_id: string;
      label: string;
    }) => {
      await attachCourseResource(courseId, input).catch(courseFailure);
      await load();
    },
    [courseId, courseFailure, load],
  );

  const detachResource = useCallback(
    async (resourceId: string) => {
      await detachCourseResource(courseId, resourceId).catch(courseFailure);
      await load();
    },
    [courseId, courseFailure, load],
  );

  const saveInstructions = useCallback(
    async (instructions: string) => {
      const updated = await updateCourse(courseId, { instructions }).catch(courseFailure);
      setCourse(updated);
    },
    [courseId, courseFailure],
  );

  const saveSyllabus = useCallback(
    async (units: { id?: string; title: string; topics: string[] }[]) => {
      await setCourseSyllabus(courseId, units).catch(courseFailure);
      await load();
    },
    [courseId, courseFailure, load],
  );

  const toggleUnit = useCallback(
    async (unitId: string, covered: boolean) => {
      await setSyllabusUnitCovered(courseId, unitId, covered).catch(courseFailure);
      await load();
    },
    [courseId, courseFailure, load],
  );

  const setArchived = useCallback(
    async (archived: boolean) => {
      const updated = await updateCourse(courseId, {
        status: archived ? "archived" : "active",
      }).catch(courseFailure);
      setCourse(updated);
    },
    [courseId, courseFailure],
  );

  const removeSession = useCallback(
    async (sessionId: string) => {
      await deleteSession(sessionId);
      await load();
    },
    [load],
  );

  const confirmDelete = useCallback(async () => {
    if (!course) return;
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      await deleteCourse(course.id, { deleteMaterials });
      router.push(scopedUrl("/courses"));
    } catch (error) {
      if (accessDenied(error)) return denyAccess();
      setDeleteError(
        error instanceof Error && error.message
          ? error.message
          : t("Delete failed"),
      );
    } finally {
      setDeleteBusy(false);
    }
  }, [course, deleteMaterials, router, t, denyAccess]);

  const materialsPath = state?.materials?.path || (course ? `course-materials/${course.id}/` : "");

  if (loading) {
    return (
      <div className="space-y-4" aria-label={t("Loading course")}>
        <div className="h-10 w-64 animate-pulse rounded bg-[var(--muted)]" />
        <div className="h-48 animate-pulse rounded-2xl bg-[var(--card)]" />
      </div>
    );
  }

  if (missing || (!course && !loadError)) {
    return (
      <div className="py-16 text-center">
        <BookOpen className="mx-auto text-[var(--muted-foreground)]" />
        <h1 className="mt-4 font-serif text-xl font-semibold">
          {t("Course not found")}
        </h1>
        <p role="alert">{ux("无权限或课程不存在", "You may not have access to this course.")}</p>
        {resuming && <button type="button" className={pageActionClass("secondary")} onClick={() => void load()}>{t("Try again")}</button>}
        <Link
          href={scopedUrl("/courses")}
          className="mt-3 inline-block text-sm text-[var(--primary)]"
        >
          {t("Back to Courses")}
        </Link>
      </div>
    );
  }

  if (loadError || !course) {
    return (
      <div className="py-16 text-center" role="alert">
        <CircleAlert className="mx-auto text-[var(--muted-foreground)]" />
        <h1 className="mt-4 font-serif text-xl font-semibold">
          {t("Could not load this course")}
        </h1>
        <div className="mt-3 flex items-center justify-center gap-3 text-sm">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 hover:bg-[var(--muted)]"
          >
            {t("Try again")}
          </button>
          <Link href={scopedUrl("/courses")} className="text-[var(--primary)]">
            {t("Back to Courses")}
          </Link>
        </div>
      </div>
    );
  }

  const resume = resuming && <CourseResume key={JSON.stringify([identityEpoch, workspace, courseId, search])}
    courseId={courseId} workspace={workspace} search={search} manual={materialLink}
    available={course.status === "active" && !!query.get("conversation")?.trim()} reload={load} />;
  if (resuming && !materialLink) return resume;

  const isGoal = course.kind === "goal";
  const selectedPanel = chosenPanel ?? (isGoal && !materialLink ? "roadmap" : "materials");
  const panelLabels: Record<SpacePanel, string> = {
    materials: ux("资料", "Materials"),
    points: ux("知识点", "Knowledge points"),
    roadmap: isGoal ? ux("学习路线", "Roadmap") : ux("考纲", "Syllabus"),
    tasks: ux("任务", "Tasks"),
    notes: ux("笔记", "Notes"),
    chat: ux("对话", "Conversations"),
  };

  const rootCount = activeSessions.filter(
    (session) => !session.preferences?.parent_session_id,
  ).length;
  // The panel reports asynchronously. Only a report that names this course can
  // open the gate; a previous course's last frame must never do it.
  const readinessForCourse = materialsReadiness?.courseId === courseId ? materialsReadiness : null;
  const courseStudyReady = readinessForCourse?.ready === true;
  const courseStudyReason = readinessForCourse?.reason ?? "loading";
  const courseStudyNotice = copy.courseStart[courseStudyReason];
  // A course chat is only grounded when the course reports readable material.
  // The ask link stays usable — general answers are still answers — but must
  // not promise citations there is nothing to ground in.
  const requiresSelection = readinessForCourse?.requiresSelection === true;
  const askIsGeneral =
    readinessForCourse?.reason === "no-materials" ||
    (readinessForCourse?.reason === "no-points" && !readinessForCourse.readableMaterial);
  const readable = readinessForCourse?.readableMaterial;
  const exerciseCount = readinessForCourse?.knowledgePointCount ?? 0;
  const courseStudyHref = studioConversationHref({
    workspace: activeWorkspaceId(), scope: courseScope(courseId),
    returnTo: `/courses/${encodeURIComponent(course.id)}#roadmap`,
  }) + "&capability=course_study";
  const uploadCourseware = () => {
    showPanel("materials");
    document.querySelector<HTMLInputElement>(`[data-course-material-upload="${CSS.escape(course.id)}"]`)?.click();
  };
  const askLink = resuming ? null : (
    <Link
      href={studioConversationHref({ workspace: activeWorkspaceId(), scope: courseScope(course.id), sessionId: activeSessions[0]?.session_id, returnTo: `/courses/${encodeURIComponent(course.id)}#${selectedPanel}` })}
      className={pageActionClass("secondary")}
    >
      <MessageSquare size={14} aria-hidden />
      {isGoal ? ux("询问自学目标", "Ask about this goal") : t("Ask about this course")}
    </Link>
  );

  return (
    <div>
      <div className="mb-5">
        <Link
          href={scopedUrl("/courses")}
          className="group inline-flex items-center gap-1.5 text-[13px] text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          <ArrowLeft
            size={15}
            strokeWidth={1.8}
            className="transition-transform group-hover:-translate-x-0.5"
          />
          {t("Courses")}
        </Link>
      </div>
      <StudioHero
        title={course.name}
        kicker={<span className="flex flex-wrap items-center gap-2">
          {isGoal ? ux("自学目标", "Self-study goal") : ux("课程", "Course")}
          <span aria-hidden>·</span>
          {course.subject_family === "stem" ? ux("理工数理", "STEM") : course.subject_family === "humanities" ? ux("文社法商", "Humanities, law and business") : ux("通用", "General")}
          {course.status === "archived" && <span className="rounded-full border border-[var(--studio-border)] px-2 py-0.5">{t("Archived")}</span>}
        </span>}
        description={course.goal?.description || course.description || undefined}
        actions={
          <div className="relative flex flex-wrap items-center gap-2">
            {readable ? <button type="button" className={`${pageActionClass()} min-w-0 max-w-full`} onClick={() => {
              showPanel("materials");
              setMaterialAction({ kind: "read", materialId: readable.id });
            }}><BookOpen size={14} className="shrink-0" aria-hidden />{ux("打开讲义", "Open handout")} · <span className="min-w-0 truncate" title={readable.filename}>{readable.filename}</span></button>
              : isGoal ? <button type="button" className={pageActionClass()} onClick={() => showPanel("roadmap")}>
                {state?.syllabus?.total ? ux("继续学习路线", "Continue roadmap") : ux("规划学习路线", "Plan a learning roadmap")}
              </button> : course.status === "active" ? <button type="button" className={pageActionClass()}
                onClick={uploadCourseware}>{ux("导入课件", "Import courseware")}</button> : null}
            {askLink && askIsGeneral && !requiresSelection && !isGoal ? (
              <Tooltip label={t("No readable course material yet — answers can't cite this course.")}>
                {askLink}
              </Tooltip>
            ) : askLink}
            {exerciseCount > 0 && <button type="button" className={pageActionClass("secondary")} onClick={() => {
              setMaterialAction({ kind: "practice" });
            }}>{exerciseCount === 1 ? ux("练一道", "Practise one question") : ux("选择知识点练习", "Choose a topic to practise")}</button>}
            <button
              type="button"
              onClick={() => setMenuOpen((open) => !open)}
              className="rounded-lg border border-[var(--border)] p-2 text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
              aria-label={t("Course actions")}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
            >
              <MoreHorizontal size={15} />
            </button>
            {menuOpen ? (
              <div className="absolute right-0 top-10 z-20 w-40 rounded-xl border border-[var(--border)] bg-[var(--popover)] p-1.5 text-[12px] shadow-xl">
                <Link
                  // Carries the course's declared starting mode, so "a new chat
                  // in this course" opens the way this course is studied rather
                  // than in whatever mode the composer was last left in.
                  href={scopedUrl(`/chat?course=${encodeURIComponent(course.id)}${
                    course.default_capability
                      ? `&capability=${encodeURIComponent(course.default_capability)}`
                      : ""
                  }`)}
                  onClick={() => setMenuOpen(false)}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-[var(--muted)]"
                >
                  <MessageSquarePlus size={13} /> {t("New course chat")}
                </Link>
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setEditOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-[var(--muted)]"
                >
                  <Pencil size={13} /> {t("Edit course")}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    void setArchived(course.status !== "archived");
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-[var(--muted)]"
                >
                  <Archive size={13} />{" "}
                  {course.status === "archived"
                    ? t("Restore course")
                    : t("Archive course")}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setDeleteError(null);
                    setDeleteMaterials(false);
                    setMaterialsCount(undefined);
                    setDeleteOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-[var(--destructive)] hover:bg-[var(--muted)]"
                >
                  <Trash2 size={13} /> {t("Delete course")}
                </button>
              </div>
            ) : null}
          </div>
        }
      >
        {course.goal && (course.goal.deadline || course.goal.weekly_minutes != null) && <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-[var(--studio-muted)]">
          {course.goal.deadline && <span>{ux("目标日期", "Target date")} <time dateTime={course.goal.deadline}>{course.goal.deadline}</time></span>}
          {course.goal.weekly_minutes != null && <span>{ux(`每周 ${course.goal.weekly_minutes} 分钟`, `${course.goal.weekly_minutes} minutes per week`)}</span>}
        </p>}
      </StudioHero>
      {resume}
      {!courseStudyReady && !requiresSelection && (
        <p
          role="status"
          className="mt-3 flex flex-wrap items-center gap-2 text-sm leading-5 text-[var(--studio-muted)]"
        >
          <CircleAlert size={14} className="mt-0.5 shrink-0" aria-hidden />
          {isGoal && courseStudyReason === "no-materials" ? <>
            <StudioEvidenceBadge level="supplement">{ux("通用知识，无原文依据", "General knowledge · no attached source")}</StudioEvidenceBadge>
            {ux("加入教材或讲义后，带引用的讲解可以回到原文。", "Add a textbook or handout to connect explanations back to the source.")}
          </> : courseStudyNotice}
        </p>
      )}

      <nav aria-label={ux("学习空间内容", "Space sections")} className="mb-4 mt-5 flex flex-wrap gap-2">
        {panels.map((panel) => <StudioPill key={panel} active={panel === selectedPanel} aria-pressed={panel === selectedPanel}
          onClick={() => showPanel(panel)}>{panelLabels[panel]}</StudioPill>)}
        {course.status === "active" && <Link href={scopedUrl(`/studio?doubt_course=${encodeURIComponent(course.id)}#studio-doubts`)}
          className="studio-pill">{ux("记录疑问", "Record a question")}</Link>}
      </nav>

      <div className={resuming ? "min-w-0" : "dt-course-layout"}>
        <div className="min-w-0 space-y-4">
          {/* Keep the parser/reporting state alive across section changes. */}
          <div>
            <CourseMaterials key={courseId} courseId={courseId} view={selectedPanel === "points" ? "points" : "materials"}
              visible={selectedPanel === "materials" || selectedPanel === "points"}
              action={materialAction} active={selectedPanel === "materials"} humanities={course.subject_family === "humanities"}
              onReadinessChange={setMaterialsReadiness} onAccessDenied={denyAccess}
              renderPractice={(material, removed, refreshMaterials, filenames) => (
                <ProbabilityPilot
                  key={JSON.stringify([material.id, material.version, material.status, removed])}
                  courseId={courseId}
                  materialId={material.id}
                  materialVersion={material.version}
                  onMaterialChanged={refreshMaterials}
                  subjectFamily={course.subject_family}
                  courseName={course.name}
                  registeredSample={courseId === probabilitySampleId}
                  materialFilenames={filenames}
                  workspace={activeWorkspaceId() || undefined}
                  visible={selectedPanel === "materials" || selectedPanel === "points"}
                  className="mb-4"
                />
              )} />
          </div>
          {selectedPanel === "materials" && <details className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4">
            <summary className="cursor-pointer text-sm font-semibold">
              {ux("关联资源", "Linked resources")}{state && ` · ${state.resources.filter(resource => resource.kind !== "notebook").length}`}
            </summary>
            <div className="mt-3">
              {state ? <CourseResources courseId={course.id} view="materials"
                resources={state.resources} onAttach={attachResource} onDetach={detachResource} />
                : <button type="button" className={pageActionClass("secondary")} onClick={() => void load()}>{ux("重试读取关联资源", "Retry loading linked resources")}</button>}
            </div>
          </details>}
          {selectedPanel === "points" && <>
            {!exerciseCount && readable && <button type="button" className={pageActionClass("secondary")} onClick={() => {
              showPanel("materials");
              setMaterialAction({ kind: "read", materialId: readable.id });
            }}>{ux("查看原文", "View original")}</button>}
            <CourseProgress state={state} courseId={courseId} />
          </>}
          {selectedPanel === "roadmap" && <>
            {courseStudyReady && <Link href={courseStudyHref} className={pageActionClass("secondary")}>
              {ux("按考纲系统学", "Study from the syllabus")}
            </Link>}
            {isGoal && <GoalRoadmap key={`${identityEpoch}:${course.id}`} courseId={course.id}
              hasRoadmap={Boolean(state?.syllabus?.total)} onConfirmed={load} />}
            <CourseSyllabus state={state} onSave={saveSyllabus} onToggle={toggleUnit} isGoal={isGoal} />
          </>}
          {selectedPanel === "tasks" && <>
            <CourseTasks courseId={courseId} courseName={course.name} />
            {courseStudyReady && <><CourseStudyPlan courseId={courseId} /><CourseReviewPack courseId={courseId} /></>}
          </>}
          {selectedPanel === "notes" && <>
            <Link href={scopedUrl(`/notebooks?course=${encodeURIComponent(course.id)}`)} className={pageActionClass("secondary")}>
              {ux("打开此空间的笔记本", "Open this space’s notebooks")}
            </Link>
            <CourseResources courseId={course.id} view="notes"
              resources={state?.resources ?? []} onAttach={attachResource} onDetach={detachResource} />
            <CourseConventions instructions={course.instructions} agentNotes={course.agent_notes} onSave={saveInstructions} />
          </>}

          {!resuming && selectedPanel === "chat" && <>
          <StudioCard className="p-4">
            <div className="flex items-center justify-between px-2 pb-2">
              <div>
                <h2 className="font-serif text-[17px] font-semibold">
                  {t("Conversations")}
                </h2>
                <p className="mt-0.5 text-[11px] text-[var(--muted-foreground)]">
                  {t("{{count}} active conversations", { count: rootCount })}
                </p>
              </div>
            </div>
            {sessionsError ? (
              <p role="alert" className="px-2 py-3 text-[12.5px] text-[var(--muted-foreground)]">
                {t("Conversations could not load")}
              </p>
            ) : (
            <OrganizedSessionList
              sessions={activeSessions}
              courses={courses}
              activeSessionId={null}
              emptyLabel={t("No conversations in this course")}
              onSelect={openCourseConversation}
              onRename={renameSession}
              onDelete={removeSession}
              onOrganize={patchSession}
            />
            )}
          </StudioCard>

          {archivedSessions.length > 0 ? (
            <details className="mt-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-3">
              <summary className="flex cursor-pointer list-none items-center gap-2 px-2 py-1 text-[13px] font-medium">
                <Archive size={14} />
                {t("Archived conversations")}
                <span className="text-[11px] font-normal text-[var(--muted-foreground)]">
                  {archivedSessions.length}
                </span>
              </summary>
              <OrganizedSessionList
                sessions={archivedSessions}
                courses={courses}
                activeSessionId={null}
                onSelect={openCourseConversation}
                onRename={renameSession}
                onDelete={removeSession}
                onOrganize={patchSession}
              />
            </details>
          ) : null}
          </>}
        </div>

        {!resuming && <CourseChatRail key={JSON.stringify([identityEpoch, activeWorkspaceId(), course.id])} course={course} sessions={activeSessions} section={selectedPanel} />}
      </div>

      <CourseDialog
        open={editOpen}
        course={course}
        onClose={() => setEditOpen(false)}
        onSave={async (input) => {
          const updated = await updateCourse(course.id, input).catch(courseFailure);
          setCourse(updated);
          setCourses((previous) =>
            previous.map((item) => (item.id === updated.id ? updated : item)),
          );
        }}
      />
      <ConfirmDialog
        open={deleteOpen}
        title={t("Delete course?")}
        confirmLabel={t("Delete course")}
        tone="danger"
        busy={deleteBusy}
        busyLabel={t("Deleting…")}
        onCancel={() => setDeleteOpen(false)}
        onConfirm={confirmDelete}
      >
        <div className="space-y-3">
          <p>
            {t(
              "Conversations will not be deleted. They will move to Unclassified.",
            )}
          </p>
          <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-[var(--border)]/70 p-3 text-[13px]">
            <input
              type="checkbox"
              checked={deleteMaterials}
              onChange={(event) => setDeleteMaterials(event.target.checked)}
              disabled={deleteBusy || typeof materialsCount !== "number"}
              className="mt-0.5"
            />
            <span>
              <span className="block font-medium">
                {ux("同时删除本课程已上传资料文件（不可恢复）", "Also delete this course's uploaded material files (cannot be recovered)")}
              </span>
              <span className="mt-1 block text-[12px] leading-relaxed text-[var(--muted-foreground)]">
                {deleteMaterials
                  ? ux(
                      "只清理这门课程自己的资料目录和解析产物，其他课程不受影响。",
                      "Only this course's own material directory and derived files are removed; other courses are not affected.",
                    )
                  : ux(
                      `取消勾选后，资料会保留在本机：${materialsPath}`,
                      `If unchecked, the files stay on this computer at: ${materialsPath}`,
                    )}
                {typeof materialsCount === "number" ? (
                  <>
                    {" "}
                    {ux(`当前共有 ${materialsCount} 份资料。`, `${materialsCount} uploaded file${materialsCount === 1 ? " is" : "s are"} present.`)}
                  </>
                ) : materialsCount === null
                  ? ux(" 暂时无法核实资料数量，原件将保留。", " Unable to verify the file count. Originals will be kept.")
                  : ux(" 正在核对资料数量…", " Checking the file count…")}
              </span>
            </span>
          </label>
        </div>
        {deleteError ? (
          <p role="alert" className="mt-2 text-[var(--destructive)]">
            {deleteError}
          </p>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}

/** Keep the shelf list consistent with the course this page just loaded. */
function upsertCourse(list: StudyCourse[], course: StudyCourse): StudyCourse[] {
  const index = list.findIndex((item) => item.id === course.id);
  if (index === -1) return [...list, course];
  const next = [...list];
  next[index] = course;
  return next;
}

function accessDenied(error: unknown) {
  return isApiError(error) && (error.status === 401 || error.status === 403 || error.status === 404);
}

function subscribeIdentity(listener: () => void): () => void {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
}

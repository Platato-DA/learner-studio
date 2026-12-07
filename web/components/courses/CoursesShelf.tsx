// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
'use client'

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import Link from 'next/link'
import { Archive, ArrowUpRight, BookOpen, CircleAlert, FileUp, Plus, Search, Target } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import CourseDialog, { type CourseDialogInput } from '@/components/courses/CourseDialog'
import { FirstCourseActions } from '@/features/learner-studio/FirstCourseActions'
import { materialDropHandlers } from '@/lib/course-material-batch'
import { ImportPrivacy } from '@/features/learner-studio/ImportPrivacy'
import { useFileFirstCourseImport } from '@/features/learner-studio/StudioQuickAsk'
import { studioConversationHref } from '@/lib/studio-conversation'
import { StudioCard, StudioHero } from '@/features/learner-studio/StudioUI'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { createCourse, listCourses, type StudyCourse, type StudySpaceKind } from '@/lib/courses-api'
import { captureClientBoundary } from '@/lib/client-cache'
import { formatRelativeTime } from '@/lib/relative-time'
import { listAllSessions, type SessionSummary } from '@/lib/session-api'
import { getTodayAgenda, type TodayAgenda } from '@/lib/today-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import {
  RECOVERY_PRINCIPAL_CHANGED,
  recoveryIdentityResolved,
  recoveryPrincipalEpoch,
} from '@/lib/recovery-principal'

export default function CoursesShelf() {
  const { t, i18n } = useTranslation()
  const { copy } = useSpaceCopy()
  const [courses, setCourses] = useState<StudyCourse[]>([])
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null)
  const [agenda, setAgenda] = useState<TodayAgenda | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [dialogKind, setDialogKind] = useState<StudySpaceKind | null>(null)
  const [courseQuery, setCourseQuery] = useState('')
  const [courseGroup, setCourseGroup] = useState<'recent' | 'all'>('all')
  const requestRef = useRef(0)
  const scope = activeWorkspaceId()
  const fileImport = useFileFirstCourseImport({
    scope,
    navigate: href => window.location.assign(href),
  })

  const load = useCallback(async () => {
    const requestId = ++requestRef.current
    const boundary = captureClientBoundary()
    const current = () => requestRef.current === requestId && boundary.isCurrent()
    setLoading(true)
    setLoadError(null)
    setSessions(null)
    setAgenda(null)
    // Optional shelf metadata may be unavailable for a limited account.
    // Only the list endpoint decides whether the shelf itself can load.
    void getTodayAgenda()
      .then(result => {
        if (current()) setAgenda(result)
      })
      .catch(() => undefined)
    void listAllSessions({ force: true })
      .then(result => {
        if (current()) setSessions(result)
      })
      .catch(() => undefined)
    try {
      const result = await listCourses({ force: true, workspaceId: scope })
      if (current()) setCourses(result)
    } catch (error: unknown) {
      if (current()) setLoadError(error instanceof Error ? error.message : '')
    } finally {
      if (current()) setLoading(false)
    }
  }, [scope])

  useEffect(() => {
    void load()
    return () => {
      requestRef.current += 1
    }
  }, [load])

  useEffect(() => {
    const url = new URL(window.location.href)
    const requested = url.searchParams.get('new')
    if (requested !== '1' && requested !== 'goal') return
    setDialogKind(requested === 'goal' ? 'goal' : 'course')
    url.searchParams.delete('new')
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
  }, [])

  const identityEpoch = useSyncExternalStore(subscribeIdentity, recoveryPrincipalEpoch, () => 0)
  const settledAtMount = useRef({
    epoch: recoveryPrincipalEpoch(),
    resolved: recoveryIdentityResolved(),
  })
  useEffect(() => {
    if (settledAtMount.current.resolved && identityEpoch !== settledAtMount.current.epoch) {
      setDialogKind(null)
      void load()
    }
  }, [identityEpoch, load])

  const conversationStats = useMemo(() => {
    const result = new Map<string, { count: number; latest: number }>()
    for (const session of sessions ?? []) {
      const id = session.preferences?.course_id
      if (!id || session.preferences?.archived || session.preferences?.parent_session_id) continue
      const previous = result.get(id)
      result.set(id, {
        count: (previous?.count ?? 0) + 1,
        latest: Math.max(previous?.latest ?? 0, Number(session.updated_at ?? 0)),
      })
    }
    return result
  }, [sessions])
  const normalizedCourseQuery = courseQuery.trim().toLowerCase()
  const matchesCourseQuery = useCallback((course: StudyCourse) => {
    if (!normalizedCourseQuery) return true
    return `${course.name} ${course.description}`.toLowerCase().includes(normalizedCourseQuery)
  }, [normalizedCourseQuery])
  const active = courses.filter(course => course.status !== 'archived' && matchesCourseQuery(course))
  const archived = courses.filter(course => course.status === 'archived' && matchesCourseQuery(course))
  const recentActive = useMemo(() => {
    const activity = (course: StudyCourse) => {
      const stats = conversationStats.get(course.id)
      return Number(stats?.latest || 0) || course.updated_at
    }
    return [...active].sort((left, right) => activity(right) - activity(left))
  }, [active, conversationStats])
  const alphabeticalActive = useMemo(
    () => [...active].sort((left, right) => left.name.localeCompare(right.name)),
    [active],
  )
  const visibleActive = courseGroup === 'recent' ? recentActive : alphabeticalActive
  const courseFacts = new Map(agenda?.courses.map(row => [row.course_id, row]))
  const formatDate = (value: string) =>
    new Intl.DateTimeFormat(i18n.language, {
      month: 'short',
      day: 'numeric',
    }).format(new Date(`${value}T00:00:00`))

  const save = async (input: CourseDialogInput) => {
    const boundary = captureClientBoundary()
    const created = await createCourse(input)
    if (!boundary.isCurrent()) return
    setCourses(previous => [...previous, created])
    window.location.assign(scopedUrl(`/courses/${encodeURIComponent(created.id)}`, scope))
  }

  const canCreate = !loading && loadError === null
  // An empty shelf already carries the same file-first import inside
  // FirstCourseActions; do not render two identical file pickers there.
  const showFileImport = canCreate && (active.length > 0 || archived.length > 0)
  return (
    <section aria-label={copy('课程', 'Courses')} {...(showFileImport && materialDropHandlers(fileImport.chooseFiles, fileImport.busy))} className="space-y-6">
      <StudioHero
        title={copy('课程', 'Courses')}
        description={copy(
          '把一门课的资料和对话放在一起，或给自学目标留一个专属空间。',
          'Keep a course’s materials and conversations together, or make room for a self-study goal.'
        )}
        actions={
          canCreate && (
            <>
              <button
                type="button"
                className={primaryClass}
                onClick={() => setDialogKind('course')}
              >
                <Plus size={17} aria-hidden />
                {courses.length ? copy('新建课程', 'New course') : t('Create your first course')}
              </button>
              {showFileImport && (
                <button
                  type="button"
                  className={secondaryClass}
                  onClick={fileImport.openFilePicker}
                  disabled={fileImport.busy}
                  aria-busy={fileImport.busy}
                >
                  <FileUp size={17} aria-hidden />
                  {fileImport.busy ? copy('正在导入…', 'Importing…') : copy('导入课件', 'Import courseware')}
                </button>
              )}
              <button
                type="button"
                className={secondaryClass}
                onClick={() => setDialogKind('goal')}
              >
                <Target size={17} aria-hidden />
                {copy('新建自学目标', 'New self-study goal')}
              </button>
              <Link className={secondaryClass} href={studioConversationHref({ workspace: scope }) + '&tools=1'}>
                {copy('学习工具', 'Study tools')}
              </Link>
            </>
          )
        }
      />

      {showFileImport && <ImportPrivacy workspace={scope} />}
      {showFileImport && fileImport.input}
      {showFileImport && fileImport.failure && (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {fileImport.failure.message}
          {fileImport.failure.retryable && (
            <button type="button" onClick={fileImport.retry} className="ml-2 underline underline-offset-4">
              {copy('重试上传', 'Retry upload')}
            </button>
          )}
        </p>
      )}

      {!loading && loadError === null && courses.length > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <label className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 py-2 text-sm text-[var(--studio-muted)] focus-within:border-[var(--studio-accent)]">
            <Search size={15} aria-hidden />
            <span className="sr-only">{copy('搜索课程', 'Search courses')}</span>
            <input
              value={courseQuery}
              onChange={event => setCourseQuery(event.target.value)}
              placeholder={copy('搜索课程名称', 'Search course names')}
              className="min-w-0 flex-1 bg-transparent text-[var(--studio-ink)] outline-none placeholder:text-[var(--studio-muted)]/70"
            />
          </label>
          <div className="inline-flex shrink-0 rounded-xl border border-[var(--studio-border)] p-0.5" role="group" aria-label={copy('课程分组', 'Course grouping')}>
            {([
              ['recent', copy('最近活跃', 'Recently active')],
              ['all', copy('全部课程', 'All courses')],
            ] as const).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={courseGroup === value}
                onClick={() => setCourseGroup(value)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${courseGroup === value ? 'bg-[var(--studio-ink)] text-[var(--studio-surface)]' : 'text-[var(--studio-muted)] hover:text-[var(--studio-ink)]'}`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {loading ? (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" aria-label={t('Loading course')}>
          {[0, 1, 2].map(index => (
            <StudioCard key={index} className="h-40 animate-pulse motion-reduce:animate-none" />
          ))}
        </div>
      ) : loadError !== null ? (
        <StudioCard className="flex min-h-32 flex-wrap items-center gap-3 p-5" role="alert">
          <CircleAlert size={18} aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="font-semibold">
              {copy('无法加载课程', 'Courses could not load')}
            </p>
            {loadError && (
              <p className="mt-1 break-words text-sm text-[var(--studio-muted)]">{loadError}</p>
            )}
          </div>
          <button type="button" className={secondaryClass} onClick={() => void load()}>
            {t('Try again')}
          </button>
        </StudioCard>
      ) : active.length > 0 ? (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {visibleActive.map(course => {
            const isGoal = course.kind === 'goal'
            const Icon = isGoal ? Target : BookOpen
            const facts = courseFacts.get(course.id)
            const conversations = conversationStats.get(course.id)
            const totalMaterials = facts?.material_state?.total ?? facts?.materials ??
              new Set(course.resources.filter(resource => resource.kind === 'course_material').map(resource => resource.ref_id)).size
            const lastActivity = Math.max(conversations?.latest ?? 0, course.updated_at || course.created_at || 0)
            const goal = course.goal
            const goalDays =
              goal?.deadline && agenda?.today
                ? (Date.parse(goal.deadline) - Date.parse(agenda.today)) / 86_400_000
                : null
            return (
              <li key={course.id} className="min-w-0">
                <StudioCard className="h-full">
                  <Link
                    href={scopedUrl(`/courses/${encodeURIComponent(course.id)}`, scope)}
                    className="group flex h-full min-h-44 min-w-0 flex-col gap-3 rounded-[inherit] p-5 hover:bg-[var(--studio-canvas)]/65 focus-visible:outline-2 focus-visible:outline-offset-2"
                  >
                    <div className="flex items-start gap-3">
                      <span
                        className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-[var(--studio-border)]"
                        style={{ color: course.color }}
                      >
                        <Icon size={18} aria-hidden />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-medium text-[var(--studio-muted)]">
                          {isGoal ? copy('自学目标', 'Self-study goal') : copy('课程', 'Course')}
                        </p>
                        <h2 className="mt-0.5 break-words font-serif text-xl font-semibold">
                          {course.name}
                        </h2>
                      </div>
                      <ArrowUpRight
                        size={16}
                        className="shrink-0 text-[var(--studio-muted)]"
                        aria-hidden
                      />
                    </div>
                    {(goal?.description || course.description) && (
                      <p className="line-clamp-2 text-sm leading-6 text-[var(--studio-muted)]">
                        {goal?.description || course.description}
                      </p>
                    )}
                    <div className="mt-auto flex flex-wrap gap-x-3 gap-y-1 border-t border-[var(--studio-border)] pt-3 text-xs text-[var(--studio-muted)]">
                      {isGoal && goal?.deadline && (
                        <span>
                          {goalDays === 0 ? (
                            copy('目标日期是今天', 'Target date today')
                          ) : goalDays !== null && goalDays > 0 ? (
                            copy(`还有 ${goalDays} 天`, `${goalDays} days left`)
                          ) : (
                            <>
                              {copy('目标日期', 'Target')} · {formatDate(goal.deadline)}
                            </>
                          )}
                        </span>
                      )}
                      {isGoal && goal?.weekly_minutes != null && (
                        <span>
                          {copy(
                            `每周 ${goal.weekly_minutes} 分钟`,
                            `${goal.weekly_minutes} min/week`
                          )}
                        </span>
                      )}
                      {isGoal && course.syllabus.length > 0 && (
                        <span>
                          {copy(
                            `路线 ${course.syllabus.length} 单元`,
                            `${course.syllabus.length} roadmap units`
                          )}
                        </span>
                      )}
                      {!isGoal && (
                        <span>{copy(`资料 ${totalMaterials} 份`, `${totalMaterials} ${totalMaterials === 1 ? 'file' : 'files'}`)}</span>
                      )}
                      {facts?.points && (
                        <span>
                          {copy(
                            `知识点 ${facts.points.total} 个`,
                            `${facts.points.total} knowledge points`
                          )}
                        </span>
                      )}
                      {!isGoal && course.syllabus.length > 0 && (
                        <span>
                          {copy('考纲覆盖', 'Syllabus coverage')}{' '}
                          {course.syllabus.filter(unit => unit.covered).length}/
                          {course.syllabus.length}
                        </span>
                      )}
                      {facts?.exam && (
                        <span>
                          {facts.exam.days === 0
                            ? copy('今天考试', 'Exam today')
                            : copy(
                                `距考试 ${facts.exam.days} 天`,
                                `Exam in ${facts.exam.days} days`
                              )}
                        </span>
                      )}
                      {conversations && (
                        <span>
                          {t('Conversations')} {conversations.count}
                        </span>
                      )}
                      {lastActivity > 0 && Number.isFinite(lastActivity) && (
                        <time dateTime={new Date(lastActivity * 1000).toISOString()}>
                          {copy('最近更新', 'Updated')} {new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium' }).format(lastActivity * 1000)}
                        </time>
                      )}
                    </div>
                  </Link>
                </StudioCard>
              </li>
            )
          })}
        </ul>
      ) : normalizedCourseQuery ? (
        <StudioCard className="flex flex-wrap items-center gap-3 p-5">
          <p className="min-w-0 flex-1 text-sm text-[var(--studio-muted)]">
            {copy('没有匹配这个搜索的课程。', 'No courses match this search.')}
          </p>
          <button type="button" className={secondaryClass} onClick={() => setCourseQuery('')}>
            {copy('清除搜索', 'Clear search')}
          </button>
        </StudioCard>
      ) : !archived.length ? (
        <StudioCard className="space-y-3 p-5 sm:p-6">
          <p className="text-[var(--studio-muted)]">
            {copy(
              '还没有课程。可以从示例开始，或添加自己的资料。',
              'Your course list is empty. Try an example or bring your own study material.'
            )}
          </p>
          <FirstCourseActions />
        </StudioCard>
      ) : null}

      {archived.length > 0 && canCreate && (
        <details className="rounded-xl border border-[var(--studio-border)] p-4">
          <summary className="cursor-pointer text-sm font-medium text-[var(--studio-muted)]">
            <Archive size={15} className="mr-2 inline" aria-hidden />
            {copy('已归档课程', 'Archived courses')} · {archived.length}
          </summary>
          <ul className="mt-2 space-y-1">
            {archived.map(course => (
              <li key={course.id}>
                <Link
                  href={scopedUrl(`/courses/${encodeURIComponent(course.id)}`, scope)}
                  className="flex items-center gap-3 rounded-lg px-2 py-2 text-sm hover:bg-[var(--studio-surface)]"
                >
                  <span className="min-w-0 flex-1 break-words">{course.name}</span>
                  {course.archived_at > 0 && (
                    <span className="text-xs text-[var(--studio-muted)]">
                      {formatRelativeTime(course.archived_at, i18n.language)}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </details>
      )}

      <CourseDialog
        open={dialogKind !== null}
        kind={dialogKind ?? 'course'}
        onClose={() => setDialogKind(null)}
        onSave={save}
      />
    </section>
  )
}

function subscribeIdentity(listener: () => void): () => void {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
}

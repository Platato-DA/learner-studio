'use client'

import { useCapabilityCatalog } from '@/features/capabilities/useCapabilityCatalog'
import { SourceConversationAction } from './SourceConversationAction'
import Link from 'next/link'
import { useEffect, useId, useRef, useState } from 'react'
import { ArrowUpRight, Check, CornerUpLeft, Paperclip, Plus } from 'lucide-react'
import { courseMaterialOriginalUrl } from '@/lib/course-materials-api'
import type { StudyCourse } from '@/lib/courses-api'
import {
  createDoubt,
  LearnerDoubtError,
  listDoubts,
  MAX_DOUBT_LENGTH,
  setDoubtResolved,
  type LearnerDoubt,
} from '@/lib/learner-doubts-api'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from './copy'
import { fieldClass, secondaryClass, useAccountEpoch } from './shared'
import { useSpaceCopy } from './space-copy'
import { StudioCard, StudioPill, StudioSectionHeading } from './StudioUI'

export function StudioDoubtWall({
  courses,
  workspace,
}: {
  courses: StudyCourse[]
  workspace: string
}) {
  const epoch = useAccountEpoch()
  return (
    <DoubtWall
      key={JSON.stringify([epoch, workspace])}
      courses={courses}
      workspace={workspace}
      epoch={epoch}
    />
  )
}

export function DoubtWall({
  courses,
  workspace,
  epoch,
  doubtId,
}: {
  courses: StudyCourse[]
  workspace: string
  epoch: number
  doubtId?: string | null
}) {
  const { copy } = useSpaceCopy()
  const { copy: studio } = useStudioCopy()
  const [rows, setRows] = useState<LearnerDoubt[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const [listError, setListError] = useState(false)
  const [writeError, setWriteError] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const { visibleCapabilities } = useCapabilityCatalog()
  const [resolved, setResolved] = useState(false)
  const [question, setQuestion] = useState('')
  const [courseId, setCourseId] = useState('')
  const heading = useId()
  const questionLabel = useId()
  const actualCourses = courses.filter(course => course.status !== 'archived')
  const currentCourse =
    actualCourses.find(course => course.id === courseId) ??
    (courseId === '' && actualCourses.length === 1 ? actualCourses[0] : undefined)
  const coursesById = new Map(courses.map(course => [course.id, course]))
  const current = () => epoch === recoveryPrincipalEpoch() && workspace === activeWorkspaceId()

  useEffect(() => {
    const preset = new URLSearchParams(window.location.search).get('doubt_course')
    if (preset) setCourseId(preset)
  }, [])

  useEffect(() => {
    let subscribed = true
    setLoading(true)
    setListError(false)
    void listDoubts(workspace)
      .then(result => {
        if (subscribed && current()) setRows(result)
      })
      .catch(() => {
        if (subscribed && current()) setListError(true)
      })
      .finally(() => {
        if (subscribed && current()) setLoading(false)
      })
    return () => {
      subscribed = false
    }
    // Only account/workspace changes and explicit retries should reload this list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspace, epoch, attempt])

  async function add(event: React.FormEvent) {
    event.preventDefault()
    if (!currentCourse || !question.trim() || loading || busy || !current()) return
    setBusy('create')
    setWriteError('')
    try {
      const saved = await createDoubt(currentCourse.id, question, workspace)
      if (!current()) return
      setRows(items => [saved, ...(items ?? [])])
      setQuestion('')
      setResolved(false)
    } catch {
      if (current())
        setWriteError(
          copy(
            '保存失败，原问题仍在这里。',
            'Could not save the question. Your text is still here.'
          )
        )
    } finally {
      setBusy(null)
    }
  }

  async function changeStatus(row: LearnerDoubt) {
    if (busy || loading || !current()) return
    setWriteError('')
    setBusy(row.id)
    try {
      const saved = await setDoubtResolved(row, !row.resolved, workspace)
      if (current())
        setRows(items => [saved, ...(items ?? []).filter(item => item.id !== saved.id)])
    } catch (error) {
      if (!current()) return
      if (error instanceof LearnerDoubtError && error.status === 409) {
        setLoading(true)
        setAttempt(value => value + 1)
        setWriteError(
          copy(
            '这条疑问刚有变动，已重新读取。',
            'The question changed. Its latest version has been requested.'
          )
        )
      } else {
        setWriteError(copy('状态没有更新，请重试。', 'The status could not be updated. Try again.'))
      }
    } finally {
      setBusy(null)
    }
  }

  const spotlight = rows?.find(row => row.id === doubtId)
  const shown = rows?.filter(row => row.resolved === resolved || row.id === doubtId)
  const focusedDoubt = useRef<string | null>(null)
  useEffect(() => {
    if (!spotlight || focusedDoubt.current === spotlight.id) return
    const element = document.getElementById(`doubt-${spotlight.id}`)
    if (element) {
      focusedDoubt.current = spotlight.id
      element.focus({ preventScroll: true })
      element.scrollIntoView?.({ block: 'nearest' })
    }
  }, [spotlight])
  const openCount = rows?.filter(row => !row.resolved).length
  return (
    <StudioCard
      id="studio-doubts"
      aria-labelledby={heading}
      className="scroll-mt-24 space-y-4 p-4 sm:p-5"
    >
      <StudioSectionHeading
        title={<span id={heading}>{copy('疑问墙', 'Question wall')}</span>}
        description={
          openCount
            ? copy(
                `${openCount} 条待解决`,
                `${openCount} ${openCount === 1 ? 'question' : 'questions'} to work through`
              )
            : undefined
        }
        actions={
          <div
            className="flex flex-wrap gap-1"
            role="group"
            aria-label={copy('疑问状态', 'Question status')}
          >
            <StudioPill
              active={!resolved}
              aria-pressed={!resolved}
              onClick={() => setResolved(false)}
            >
              {copy('未解决', 'Open')}
            </StudioPill>
            <StudioPill active={resolved} aria-pressed={resolved} onClick={() => setResolved(true)}>
              {copy('已解决', 'Resolved')}
            </StudioPill>
          </div>
        }
      />

      {actualCourses.length > 0 ? (
        <form
          onSubmit={event => void add(event)}
          className="space-y-2 rounded-xl border border-[var(--studio-border)] bg-[var(--studio-canvas)] p-3"
        >
          <label htmlFor={questionLabel} className="sr-only">
            {copy('记录疑问', 'Record a question')}
          </label>
          <textarea
            id={questionLabel}
            rows={2}
            value={question}
            maxLength={MAX_DOUBT_LENGTH}
            readOnly={busy === 'create'}
            onChange={event => setQuestion(event.target.value)}
            placeholder={copy('一句话记下你卡在哪里', 'Write the question you’re stuck on')}
            className={`${fieldClass} min-w-0 resize-y`}
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex min-w-0 max-w-full flex-wrap items-center gap-2 text-xs text-[var(--studio-muted)]">
              {copy('所属学习空间', 'Learning space for this question')}
              <select
                value={currentCourse?.id ?? ''}
                onChange={event => setCourseId(event.target.value)}
                disabled={busy === 'create'}
                className={`${fieldClass} w-auto min-w-0 max-w-full py-2 sm:max-w-56`}
              >
                <option value="">{copy('选择空间', 'Choose a space')}</option>
                {actualCourses.map(course => (
                  <option value={course.id} key={course.id}>
                    {course.name}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={loading || busy !== null || !currentCourse || !question.trim()}
              className={secondaryClass}
            >
              <Plus size={15} aria-hidden />
              {busy === 'create' ? copy('正在保存…', 'Saving…') : copy('记下疑问', 'Save question')}
            </button>
          </div>
        </form>
      ) : (
        <p className="text-sm text-[var(--studio-muted)]">
          <Link
            href={scopedUrl('/courses', workspace)}
            className="font-medium text-[var(--studio-accent)] underline-offset-4 hover:underline"
          >
            {copy('打开学习空间', 'Open learning spaces')}
          </Link>{' '}
          {copy('后，把卡住的地方记在课程或目标里。', 'to give your question a course or goal.')}
        </p>
      )}

      {writeError && (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {writeError}
        </p>
      )}
      {listError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-3 text-sm text-[var(--destructive)]"
        >
          {copy('疑问暂时无法读取。', 'Could not load your questions.')}
          <button
            type="button"
            onClick={() => setAttempt(value => value + 1)}
            className={secondaryClass}
          >
            {copy('重试读取', 'Reload questions')}
          </button>
        </div>
      ) : shown === undefined ? (
        <p role="status" className="text-sm text-[var(--studio-muted)]">
          {copy('正在读取疑问…', 'Loading questions…')}
        </p>
      ) : shown.length === 0 ? (
        <p className="text-sm text-[var(--studio-muted)]">
          {resolved
            ? copy('还没有已解决的疑问。', 'No resolved questions yet.')
            : copy('目前没有未解决的疑问。', 'No open questions right now.')}
        </p>
      ) : (
        <ul className="divide-y divide-[var(--studio-border)]">
          {shown.map(row => {
            const course = coursesById.get(row.course_id)
            const query = new URLSearchParams({ course: row.course_id, doubt: row.id })
            return (
              <li key={row.id} id={`doubt-${row.id}`} tabIndex={row.id === doubtId ? -1 : undefined}
                  className={`min-w-0 space-y-3 py-4 first:pt-0 last:pb-0 ${row.id === doubtId ? 'rounded-lg bg-[var(--studio-accent-wash)] px-2' : ''}`}>
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                  <div className="min-w-0 flex-1 basis-52">
                    {course && (
                      <p className="text-xs font-medium text-[var(--studio-muted)]">
                        {course.name}
                      </p>
                    )}
                    <p className="mt-1 whitespace-pre-wrap text-sm font-semibold leading-6 [overflow-wrap:anywhere]">
                      {row.text}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {!row.resolved && course?.status === 'active' && (
                      <Link
                        href={scopedUrl(`/studio/study?${query}`, workspace)}
                        className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-[var(--studio-accent-wash)] px-3 text-sm font-semibold text-[var(--studio-ink)] focus-visible:outline-2 focus-visible:outline-[var(--studio-accent)]"
                      >
                        {copy('学习这个问题', 'Study this question')}
                        <ArrowUpRight size={14} aria-hidden />
                      </Link>
                    )}
                    {course?.subject_family === 'stem' && course.status === 'active' && !row.resolved && (
                      ([
                        ['deep_solve', '分步解题', 'Step-by-step solving'],
                        ['visualize', '画图理解', 'Visual explanation'],
                      ] as const).filter(([mode]) => visibleCapabilities.some(capability => capability.value === mode))
                        .map(([mode, cn, en]) => <SourceConversationAction key={mode} mode={mode}
                          card={`doubt:${row.id}`} workspace={workspace} courseId={row.course_id}
                          prompt={row.text} label={copy(cn, en)} />)
                    )}
                    <button
                      type="button"
                      disabled={loading || busy !== null}
                      className={secondaryClass}
                      onClick={() => void changeStatus(row)}
                    >
                      {row.resolved ? (
                        <CornerUpLeft size={14} aria-hidden />
                      ) : (
                        <Check size={14} aria-hidden />
                      )}
                      {row.resolved
                        ? copy('重新打开', 'Reopen')
                        : copy('标为已解决', 'Mark resolved')}
                    </button>
                  </div>
                </div>
                {row.matches.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-medium text-[var(--studio-muted)]">
                      {copy('可能相关的知识点', 'Possibly related knowledge points')}
                    </p>
                    <ul className="flex flex-wrap gap-2">
                      {row.matches.map(match => (
                        <li
                          key={`${match.material_id}:${match.point_id}`}
                          className="min-w-0 max-w-full"
                        >
                          <a
                            href={courseMaterialOriginalUrl(row.course_id, match.material_id, match.version, workspace, match.page)}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex max-w-full flex-wrap items-center gap-x-1.5 rounded-lg border border-[var(--studio-border)] px-2.5 py-1.5 text-xs text-[var(--studio-muted)] hover:underline"
                          >
                            <Paperclip size={12} aria-hidden />
                            <span className="break-words font-medium">{match.title}</span>
                            <span className="break-words">
                              {match.filename} ·{' '}
                              {studio.courseware.pageRef(match.page_kind, match.page)}
                            </span>
                            <span>
                              {match.matched_by === 'title'
                                ? copy('标题匹配', 'Title match')
                                : copy('关键词匹配', 'Keyword match')}
                            </span>
                          </a>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {row.related_questions.length > 0 && (
                  <div className="space-y-1.5 text-xs text-[var(--studio-muted)]">
                    <p className="font-medium">
                      {copy('关键词相近的旧疑问', 'Earlier questions with similar keywords')}
                    </p>
                    <ul className="space-y-1 border-l border-[var(--studio-border)] pl-2.5">
                      {row.related_questions.map(question => (
                        <li key={question.id} className="line-clamp-2 [overflow-wrap:anywhere]">
                          {question.text}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </StudioCard>
  )
}

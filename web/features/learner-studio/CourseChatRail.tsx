'use client'

import { useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowUpRight, MessageSquare, SendHorizonal } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { shouldSubmitOnEnter } from '@/lib/composer-keyboard'
import { useAutoSizedTextarea } from '@/lib/use-auto-sized-textarea'
import { questionDraftHref } from '@/lib/learner-composer'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { courseScope, studioConversationHref } from '@/lib/studio-conversation'
import { courseRecoveryKey, readCourseValue, storeCourseValue } from '@/lib/course-recovery'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import type { StudyCourse } from '@/lib/courses-api'
import type { SessionSummary } from '@/lib/session-api'
import { fieldClass, primaryClass, secondaryClass } from './shared'
import { useWorkbenchCopy } from './workbench-copy'
import { useCourseSource } from './reasoning/WorkbenchEntry'
import { railCopy } from './launch/rail-copy'
import { useSpaceCopy } from './space-copy'

const RECENT_CHATS_SHOWN = 5

/**
 * Enter the real learning workspace without starting a second transcript.
 * A typed question is handed to the composer as a draft for the learner to send.
 */
export function CourseChatRail({
  course,
  sessions,
  section,
}: {
  course: StudyCourse
  sessions: SessionSummary[]
  section?: string
}) {
  const { t } = useTranslation()
  const copy = useWorkbenchCopy()
  const { copy: ux, language } = useSpaceCopy()
  const labels = railCopy[language]
  const router = useRouter()
  const workspace = activeWorkspaceId()
  const draftKey = courseRecoveryKey(workspace, course.id, 'question')
  const [question, setQuestion] = useState(() => readCourseValue(draftKey) ?? '')
  const [storageError, setStorageError] = useState(false)
  const [stageError, setStageError] = useState(false)
  const [staging, setStaging] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const stagingRef = useRef(false)
  useAutoSizedTextarea(textareaRef, question, { min: 56, max: 160 })

  const recent = [...sessions]
    .sort((a, b) => (b.updated_at ?? 0) - (a.updated_at ?? 0))
    .slice(0, RECENT_CHATS_SHOWN)
  const scope = courseScope(course.id)
  const returnTo = `/courses/${encodeURIComponent(course.id)}${section ? `#${section}` : ''}`
  const directUrl = useCourseSource(course.id, workspace) ?? studioConversationHref({ workspace, scope, returnTo })
  const chatUrl = studioConversationHref({ workspace, scope, sessionId: recent[0]?.session_id, returnTo })

  const ask = async () => {
    const text = question.trim()
    if (!text || stagingRef.current) return
    const epoch = recoveryPrincipalEpoch()
    const assertCurrent = () => {
      if (epoch !== recoveryPrincipalEpoch() || activeWorkspaceId() !== workspace)
        throw new DOMException('Conversation scope changed.', 'AbortError')
    }
    stagingRef.current = true
    setStageError(false)
    setStaging(true)
    try {
      const href = await questionDraftHref(chatUrl, text, workspace, assertCurrent)
      assertCurrent()
      router.push(href)
      if (readCourseValue(draftKey) === question) storeCourseValue(draftKey, '')
    } catch {
      // Stay put with the text intact; losing the question silently is worse
      // than telling the learner to carry it across themselves.
      setStageError(true)
    } finally {
      setStaging(false)
      stagingRef.current = false
    }
  }

  return (
    <aside aria-label={copy.dialog} className="dt-course-rail rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4">
      <div className="flex items-start gap-2.5">
        <MessageSquare
          size={16}
          strokeWidth={1.8}
          className="mt-0.5 shrink-0 text-[var(--muted-foreground)]"
          aria-hidden
        />
        <div className="min-w-0">
          <h2 className="font-serif text-[15px] font-semibold">
            {ux('本课对话', 'Course conversation')}
          </h2>
          <p className="mt-0.5 truncate text-[11px] text-[var(--muted-foreground)]">
            {course.name}
          </p>
        </div>
      </div>

      <Link href={directUrl} prefetch={false} className={`${primaryClass} mt-3 w-full`}
        onClick={event => {
          if (staging || (question.trim() && !window.confirm(labels.leaveDraft))) event.preventDefault()
        }}>
        {labels.direct}<ArrowUpRight size={14} aria-hidden />
      </Link>

      {recent.length > 0 ? (
        <div className="mt-3">
          <p className="px-1 text-[11px] font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('Recent chats')}
          </p>
          <ul className="mt-1 space-y-0.5">
            {recent.map((session) => (
              <li key={session.session_id}>
                <Link
                  href={studioConversationHref({ workspace, scope, sessionId: session.session_id, returnTo })}
                  className="block truncate rounded-lg px-2 py-1.5 text-[12.5px] text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/60"
                >
                  {session.title?.trim() || t('(untitled chat)')}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="mt-3">
        <label htmlFor="course-rail-question" className="sr-only">
          {copy.askLabel(course.name)}
        </label>
        <textarea
          id="course-rail-question"
          ref={textareaRef}
          rows={2}
          value={question}
          onChange={(event) => {
            const value = event.target.value
            setQuestion(value)
            setStorageError(!storeCourseValue(draftKey, value))
          }}
          onKeyDown={(event) => {
            if (shouldSubmitOnEnter(event)) {
              event.preventDefault()
              void ask()
            }
          }}
          placeholder={copy.askPlaceholder(course.name)}
          className={`${fieldClass} resize-none leading-5`}
        />
        {storageError && question && (
          <p role="status" className="mt-1 text-xs text-[var(--destructive)]">
            {ux('未能暂存问题，离开前请复制。', 'Could not save the question. Copy it before leaving.')}
          </p>
        )}
        {stageError ? (
          <p role="alert" className="mt-1.5 text-[12px] text-[var(--destructive)]">
            {t(
              "Couldn't stage your question. Copy it and open the chat directly.",
            )}
          </p>
        ) : null}
        {question.trim() ? (
          <button type="button" onClick={() => void ask()} disabled={staging} className={`${secondaryClass} mt-2 w-full`}>
            {ux('带草稿进入对话', 'Open chat with draft')}
            <SendHorizonal size={14} aria-hidden />
          </button>
        ) : (
          <Link href={chatUrl} className={`${secondaryClass} mt-2 w-full`}>
            {recent.length ? ux('继续本课对话', 'Continue this course conversation') : ux('打开本课对话', 'Open this course conversation')}
            <ArrowUpRight size={14} aria-hidden />
          </Link>
        )}
      </div>
    </aside>
  )
}

export default CourseChatRail

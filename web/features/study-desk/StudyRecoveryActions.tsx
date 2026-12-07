'use client'

import { useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { questionDraftHref } from '@/lib/learner-composer'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { type StudyOutcome } from '@/lib/chat-outcome'
import { listCourseMaterials, retryCourseMaterial } from '@/lib/course-materials-api'

const action = 'inline-flex min-h-9 items-center rounded-lg border border-[var(--border)] px-3 text-xs hover:bg-[var(--muted)]'

export function StudyRecoveryActions({ outcome, course, question, onRetry, onSources }: {
  outcome: StudyOutcome; course?: string | null; question: string; onRetry?: () => void; onSources?: () => void
}) {
  const { copy } = useSpaceCopy()
  const router = useRouter()
  const workspace = activeWorkspaceId()
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState('')
  const courseHref = course ? scopedUrl(`/courses/${encodeURIComponent(course)}#materials`, workspace) : ''
  const sourceLabel = outcome === 'no_evidence' ? copy('补充资料', 'Add material') :
    outcome === 'unverified_answer' ? copy('查看原件', 'Open originals') : copy('查看资料状态', 'Check materials')
  const general = scopedUrl('/chat?from=studio&scope=general', workspace)
  async function act(action: 'general' | 'reread') {
    if (pending) return
    setPending(true); setFeedback('')
    const epoch = recoveryPrincipalEpoch()
    const assertCurrent = () => {
      if (workspace !== activeWorkspaceId() || epoch !== recoveryPrincipalEpoch()) throw new DOMException('Scope changed', 'AbortError')
    }
    try {
      if (action === 'general') {
        router.push(question ? await questionDraftHref(general, question, workspace, assertCurrent) : general)
      } else if (course) {
        const { materials } = await listCourseMaterials(course)
        assertCurrent()
        const candidates = materials.filter(row => !['queued', 'parsing'].includes(row.status) &&
          (row.status !== 'ready' || !row.knowledge_points.length))
        if (candidates.length !== 1) { router.push(courseHref); return }
        await retryCourseMaterial(course, candidates[0].id)
        assertCurrent()
        setFeedback(copy('已开始重新读取。', 'Rereading started.'))
      }
    } catch {
      if (workspace === activeWorkspaceId() && epoch === recoveryPrincipalEpoch())
        setFeedback(copy('未能完成，请重试。', 'The action did not finish. Try again.'))
    } finally { setPending(false) }
  }
  return <div className="mt-2 flex flex-wrap items-center gap-2">
    {(outcome === 'no_evidence' || outcome === 'needs_scope') && <button type="button" className={action} disabled={pending} onClick={() => void act('general')}>
      {copy('用通用问答继续', 'Continue in general chat')}
    </button>}
    {outcome === 'material_unreadable' && course &&
      <button type="button" className={action} disabled={pending} onClick={() => void act('reread')}>{copy('重新读取', 'Read again')}</button>}
    {['no_evidence', 'material_unreadable', 'unverified_answer'].includes(outcome) && (
      onSources ? <button type="button" className={action} onClick={onSources}>{sourceLabel}</button> :
      courseHref ? <Link className={action} href={courseHref}>{sourceLabel}</Link> : null)}
    {(outcome === 'model_error' || outcome === 'unverified_answer') && onRetry &&
      <button type="button" className={action} onClick={onRetry}>{copy('重试一次', 'Try again')}</button>}
    {outcome === 'model_error' && <Link href={scopedUrl('/settings/llm', workspace)} className={action}>{copy('连接模型', 'Connect a model')}</Link>}
    {outcome === 'needs_scope' && <Link className={action} href={scopedUrl('/courses', workspace)}>{copy('选择课程', 'Choose a course')}</Link>}
    {feedback && <span role="status" className="text-xs">{feedback}</span>}
  </div>
}
